import asyncio
import os
import json
import tempfile
from typing import List, Optional
from contextlib import asynccontextmanager
from collections.abc import AsyncIterator
from dataclasses import dataclass

# Use the high-level FastMCP server and Pydantic for models
from mcp.server.fastmcp import FastMCP, Context
from pydantic import BaseModel

from mcp_dabmusic.dab_api import DabApiClient


# --- Pydantic Models for Tool Output ---
class SearchResultItem(BaseModel):
    id: str
    type: str
    title: str
    artist: str
    album: Optional[str] = None


# --- Lifespan Context for Shared State ---
@dataclass
class AppContext:
    api_client: DabApiClient
    mpv_process: Optional[asyncio.subprocess.Process] = None
    ipc_writer: Optional[asyncio.StreamWriter] = None


# --- Lifespan Management ---
@asynccontextmanager
async def app_lifespan(server: FastMCP) -> AsyncIterator[AppContext]:
    """Manage mpv lifecycle and IPC connection."""
    tmpdir = tempfile.gettempdir()
    ipc_socket_path = os.path.join(tmpdir, f"mpv-socket-{os.getpid()}")
    
    mpv_process = None
    ipc_writer = None

    try:
        # Start mpv in idle mode with IPC server
        mpv_process = await asyncio.create_subprocess_exec(
            "mpv",
            "--idle",
            f"--input-ipc-server={ipc_socket_path}",
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )

        # Wait for the socket file to be created by mpv
        for _ in range(20):  # Wait up to 2 seconds
            if os.path.exists(ipc_socket_path):
                break
            await asyncio.sleep(0.1)
        else:
            raise RuntimeError(f"mpv IPC socket not found at {ipc_socket_path} after 2s")

        # Connect to the mpv IPC socket
        _, ipc_writer = await asyncio.open_unix_connection(ipc_socket_path)
        
        print(f"DabMusicService started, connected to mpv IPC at {ipc_socket_path}")
        yield AppContext(api_client=DabApiClient(), mpv_process=mpv_process, ipc_writer=ipc_writer)

    finally:
        # Cleanup on shutdown
        print("Stopping DabMusicService...")
        if ipc_writer:
            try:
                # Tell mpv to quit
                ipc_writer.write(b'{ "command": ["quit"] }\n')
                await ipc_writer.drain()
                ipc_writer.close()
                await ipc_writer.wait_closed()
            except (BrokenPipeError, ConnectionResetError):
                # mpv might have already exited
                pass
        
        if mpv_process and mpv_process.returncode is None:
            try:
                mpv_process.terminate()
                await asyncio.wait_for(mpv_process.wait(), timeout=2.0)
            except asyncio.TimeoutError:
                mpv_process.kill()
            await mpv_process.wait()

        if os.path.exists(ipc_socket_path):
            try:
                os.remove(ipc_socket_path)
            except OSError:
                pass
            
        print("DabMusicService stopped.")


# --- Server Initialization ---
mcp = FastMCP(
    name="dab-music-player",
    instructions="Play music from DAB API using mpv.",
    lifespan=app_lifespan,
)

# --- IPC Helper ---
async def send_mpv_command(ctx: Context, command: dict):
    """Sends a command to the mpv IPC socket."""
    writer = ctx.request_context.lifespan_context.ipc_writer
    if not writer or writer.is_closing():
        await ctx.error("mpv IPC connection not available.")
        return

    message = json.dumps(command) + '\n'
    try:
        writer.write(message.encode('utf-8'))
        await writer.drain()
    except (BrokenPipeError, ConnectionResetError) as e:
        await ctx.error(f"Failed to send command to mpv: {e}")


# --- Tool Definitions ---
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

    await ctx.info(
        f"API returned {len(search_response.results)} results for '{query}' ({type})"
    )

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
    """Loads a list of URLs into mpv for playback."""
    if not urls:
        await ctx.error("No URLs to play.")
        return

    for i, url in enumerate(urls):
        mode = "replace" if i == 0 else "append"
        command = {"command": ["loadfile", url, mode]}
        await send_mpv_command(ctx, command)
    
    await ctx.info(f"Sent {len(urls)} tracks to mpv.")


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

    query_lower = query.lower()
    album_keywords = ["album", "lp", "ep", "soundtrack", "ost"]
    artist_keywords = ["by", "from", "artist", "band", "singer"]
    is_album_query = any(keyword in query_lower for keyword in album_keywords)
    is_artist_query = any(keyword in query_lower for keyword in artist_keywords)

    if is_album_query:
        search_order = ["album", "track", "artist"]
    elif is_artist_query:
        search_order = ["artist", "album", "track"]
    else:
        search_order = ["track", "album", "artist"]

    await ctx.info(f"Searching for '{query}' with strategy: {' -> '.join(search_order)}")

    best_result = None
    best_type = None

    for search_type in search_order:
        search_response = await api_client.search(query, search_type)
        if search_response.results:
            best_result = search_response.results[0]
            best_type = search_type
            await ctx.info(
                f"Found {search_type}: {getattr(best_result, 'title', getattr(best_result, 'name', 'Unknown'))}"
            )
            break

    if not best_result:
        await ctx.error(f"No results found for '{query}'")
        return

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
            urls = [await api_client.get_stream_url(track.id) for track in album.tracks]
            urls = [url for url in urls if url]
            if urls:
                await ctx.info(f"Found {len(urls)} tracks in album. Starting playback.")
                await _play_urls(ctx, urls)
            else:
                await ctx.error("Could not get stream URLs for album tracks")
        else:
            await ctx.error(f"Could not fetch album details for {best_result.id}")

    elif best_type == "artist":
        await ctx.info(f"Playing top tracks for artist: {best_result.name}")
        track_search = await api_client.search(best_result.name, "track")
        if track_search.results:
            urls = []
            for track in track_search.results[:10]:
                if best_result.name.lower() in track.artist.lower():
                    stream_url = await api_client.get_stream_url(track.id)
                    if stream_url:
                        urls.append(stream_url)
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
    await send_mpv_command(ctx, {"command": ["stop"]})
    await ctx.info("Sent stop command to mpv.")


# --- Main Execution ---
def main():
    """Entry point for the direct execution server."""
    mcp.run(transport="streamable-http")


if __name__ == "__main__":
    main()