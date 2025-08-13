import argparse
import asyncio
import os
import tempfile
from typing import List, Optional
from contextlib import asynccontextmanager
from collections.abc import AsyncIterator

# Use the high-level FastMCP server and Pydantic for models
from mcp.server.fastmcp import FastMCP, Context
from pydantic import BaseModel

from mcp_dabmusic.dab_api import DabApiClient


# --- Pydantic Models for Tool Output ---
# Replaces McpModel with standard Pydantic BaseModel
class SearchResultItem(BaseModel):
  id: str
  type: str
  title: str
  artist: str
  album: Optional[str] = None


# --- Lifespan Context for Shared State ---
# This holds resources that are available to all tool calls
from dataclasses import dataclass

@dataclass
class AppContext:
  api_client: DabApiClient
  player: str
  current_player_process: Optional[asyncio.subprocess.Process] = None


# --- Argument Parsing ---
# We parse args globally to make them available to the lifespan context
parser = argparse.ArgumentParser(description="MCP service for DAB Music API")
parser.add_argument(
  "--player",
  default="mpv",
  choices=["mpv", "vlc", "mpg123"],
  help="The local media player to use.",
)
args = parser.parse_args()


# --- Lifespan Management ---
@asynccontextmanager
async def app_lifespan(server: FastMCP) -> AsyncIterator[AppContext]:
  """Manage application lifecycle with type-safe context."""
  # Initialize resources on startup
  api_client = DabApiClient()
  player = args.player  # Get player from parsed arguments
  try:
    print(f"Starting DabMusicService with player: {player}")
    yield AppContext(api_client=api_client, player=player)
  finally:
    # Cleanup on shutdown if needed
    print("DabMusicService stopped.")


# --- Server Initialization ---
mcp = FastMCP(
  name="dab-music-player", instructions="Play music from DAB API", lifespan=app_lifespan
)

# --- Tool Definitions ---
# Replaces the class-based approach with standalone functions and decorators


@mcp.tool()
async def search(
  ctx: Context[None, AppContext], query: str, type: str
) -> List[SearchResultItem]:
  """Search for tracks, albums, or artists"""
  if type not in ["track", "album", "artist"]:
    await ctx.error("Invalid search type. Must be one of: track, album, artist")
    return []

  api_client = ctx.request_context.lifespan_context.api_client
  search_response = await api_client.search(query, type)
  
  # Debug output
  await ctx.info(f"API returned {len(search_response.results)} results for '{query}' ({type})")
  
  results = []
  for item in search_response.results:
    if item.type == "track":
      results.append(
        SearchResultItem(
          id=item.id,
          type="track",
          title=item.title,
          artist=item.artist,
          album=item.album_title,
        )
      )
    elif item.type == "album":
      results.append(
        SearchResultItem(id=item.id, type="album", title=item.title, artist=item.artist)
      )
    elif item.type == "artist":
      results.append(
        SearchResultItem(id=item.id, type="artist", title=item.name, artist=item.name)
      )

  await ctx.info(f"Found {len(results)} results for '{query}' ({type}).")
  return results


async def _stop_current_player(ctx: Context[None, AppContext]):
  """Stop the currently running player process if any"""
  app_context = ctx.request_context.lifespan_context
  if app_context.current_player_process:
    try:
      await ctx.info("Stopping current playback...")
      app_context.current_player_process.terminate()
      try:
        await asyncio.wait_for(app_context.current_player_process.wait(), timeout=3.0)
      except asyncio.TimeoutError:
        await ctx.info("Force killing player process...")
        app_context.current_player_process.kill()
        await app_context.current_player_process.wait()
      app_context.current_player_process = None
      await ctx.info("Playback stopped.")
    except Exception as e:
      await ctx.error(f"Error stopping player: {e}")
      app_context.current_player_process = None


async def _play_urls(ctx: Context[None, AppContext], urls: List[str]):
  app_context = ctx.request_context.lifespan_context
  player = app_context.player
  
  # Stop any current playback before starting new one
  await _stop_current_player(ctx)
  
  m3u8_content = "#EXTM3U\n" + "\n".join(urls)

  with tempfile.NamedTemporaryFile(mode="w", suffix=".m3u8", delete=False) as f:
    f.write(m3u8_content)
    playlist_file = f.name

  await ctx.info(f"Starting player '{player}' with playlist {playlist_file}")
  try:
    proc = await asyncio.create_subprocess_exec(player, playlist_file)
    app_context.current_player_process = proc
    await proc.communicate()
    if proc.returncode != 0 and proc.returncode != -15:  # -15 is SIGTERM (normal stop)
      await ctx.error(f"Player '{player}' exited with error code {proc.returncode}")
    app_context.current_player_process = None
  except FileNotFoundError:
    await ctx.error(f"Player '{player}' not found. Please ensure it is in your PATH.")
    app_context.current_player_process = None
  except Exception as e:
    await ctx.error(f"Failed to start player: {e}")
    app_context.current_player_process = None
  finally:
    os.remove(playlist_file)


@mcp.tool()
async def play_song(ctx: Context[None, AppContext], track_id: str):
  """Play a single song by its ID"""
  api_client = ctx.request_context.lifespan_context.api_client
  stream_url = await api_client.get_stream_url(track_id)
  if not stream_url:
    await ctx.error(f"Could not get stream URL for track {track_id}")
    return

  await _play_urls(ctx, [stream_url])


@mcp.tool()
async def play_album(ctx: Context[None, AppContext], album_id: str):
  """Play an entire album by its ID"""
  api_client = ctx.request_context.lifespan_context.api_client
  album = await api_client.get_album(album_id)
  if not album or not album.tracks:
    await ctx.error(f"Could not find tracks for album {album_id}")
    return

  urls = []
  for track in album.tracks:
    stream_url = await api_client.get_stream_url(track.id)
    if stream_url:
      urls.append(stream_url)

  if not urls:
    await ctx.error(f"Could not get stream URLs for any tracks in album {album_id}")
    return

  await ctx.info(
    f"Found {len(urls)} tracks for album '{album.title}'. Starting playback."
  )
  await _play_urls(ctx, urls)


@mcp.tool()
async def play_with_query(ctx: Context[None, AppContext], query: str):
  """Intelligently search and play music based on a query. 
  
  Automatically detects whether the query is for:
  - A specific track (plays the track)
  - An album (plays the entire album)
  - An artist (plays their top tracks)
  
  Args:
    query: Natural language query like "coldplay yellow", "the beatles abbey road", or "taylor swift"
  """
  api_client = ctx.request_context.lifespan_context.api_client
  
  # Try to detect query type based on common patterns
  query_lower = query.lower()
  
  # Keywords that suggest album search
  album_keywords = ['album', 'lp', 'ep', 'soundtrack', 'ost']
  # Keywords that suggest artist search  
  artist_keywords = ['by', 'from', 'artist', 'band', 'singer']
  
  # Check if query contains album-specific keywords
  is_album_query = any(keyword in query_lower for keyword in album_keywords)
  # Check if query contains artist-specific keywords
  is_artist_query = any(keyword in query_lower for keyword in artist_keywords)
  
  # Search strategy: try track first, then album, then artist
  search_order = []
  
  if is_album_query:
    search_order = ["album", "track", "artist"]
  elif is_artist_query:
    search_order = ["artist", "album", "track"]
  else:
    # Default: assume looking for a specific track first
    search_order = ["track", "album", "artist"]
  
  await ctx.info(f"Searching for '{query}' with strategy: {' -> '.join(search_order)}")
  
  best_result = None
  best_type = None
  
  # Try each search type in order
  for search_type in search_order:
    search_response = await api_client.search(query, search_type)
    
    if search_response.results:
      best_result = search_response.results[0]  # Take first result
      best_type = search_type
      await ctx.info(f"Found {search_type}: {getattr(best_result, 'title', getattr(best_result, 'name', 'Unknown'))}")
      break
  
  if not best_result:
    await ctx.error(f"No results found for '{query}'")
    return
  
  # Play based on what we found
  if best_type == "track":
    await ctx.info(f"Playing track: {best_result.title} by {best_result.artist}")
    stream_url = await api_client.get_stream_url(best_result.id)
    if stream_url:
      await _play_urls(ctx, [stream_url])
    else:
      await ctx.error(f"Could not get stream URL for track {best_result.id}")
      
  elif best_type == "album":
    await ctx.info(f"Playing album: {best_result.title} by {best_result.artist}")
    album = await api_client.get_album(best_result.id)
    if album and album.tracks:
      urls = []
      for track in album.tracks:
        stream_url = await api_client.get_stream_url(track.id)
        if stream_url:
          urls.append(stream_url)
      
      if urls:
        await ctx.info(f"Found {len(urls)} tracks in album. Starting playback.")
        await _play_urls(ctx, urls)
      else:
        await ctx.error(f"Could not get stream URLs for album tracks")
    else:
      await ctx.error(f"Could not fetch album details for {best_result.id}")
      
  elif best_type == "artist":
    await ctx.info(f"Playing top tracks for artist: {best_result.name}")
    # Search for popular tracks by this artist
    track_search = await api_client.search(best_result.name, "track")
    
    if track_search.results:
      # Play up to 10 top tracks from this artist
      urls = []
      track_count = 0
      for track in track_search.results[:10]:  # Limit to 10 tracks
        if track.artist.lower() in best_result.name.lower() or best_result.name.lower() in track.artist.lower():
          stream_url = await api_client.get_stream_url(track.id)
          if stream_url:
            urls.append(stream_url)
            track_count += 1
      
      if urls:
        await ctx.info(f"Found {len(urls)} tracks for {best_result.name}. Starting playback.")
        await _play_urls(ctx, urls)
      else:
        await ctx.error(f"Could not get stream URLs for any tracks by {best_result.name}")
    else:
      await ctx.error(f"Could not find tracks for artist {best_result.name}")


@mcp.tool()
async def stop(ctx: Context[None, AppContext]):
  """Stop the currently playing music"""
  await _stop_current_player(ctx)


# --- Main Execution ---
def main():
  """Entry point for the direct execution server."""
  # The mcp object is already configured with the lifespan that uses the parsed args
  mcp.run()


if __name__ == "__main__":
  main()
