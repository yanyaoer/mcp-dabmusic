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


async def _play_urls(ctx: Context[None, AppContext], urls: List[str]):
  player = ctx.request_context.lifespan_context.player
  m3u8_content = "#EXTM3U\n" + "\n".join(urls)

  with tempfile.NamedTemporaryFile(mode="w", suffix=".m3u8", delete=False) as f:
    f.write(m3u8_content)
    playlist_file = f.name

  await ctx.info(f"Starting player '{player}' with playlist {playlist_file}")
  try:
    proc = await asyncio.create_subprocess_exec(player, playlist_file)
    await proc.communicate()
    if proc.returncode != 0:
      await ctx.error(f"Player '{player}' exited with error code {proc.returncode}")
  except FileNotFoundError:
    await ctx.error(f"Player '{player}' not found. Please ensure it is in your PATH.")
  except Exception as e:
    await ctx.error(f"Failed to start player: {e}")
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


# --- Main Execution ---
def main():
  """Entry point for the direct execution server."""
  # The mcp object is already configured with the lifespan that uses the parsed args
  mcp.run()


if __name__ == "__main__":
  main()
