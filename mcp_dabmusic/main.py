import argparse
import asyncio
import os
import json
import tempfile
import signal
from typing import List, Optional, Literal
from contextlib import asynccontextmanager
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

# Starlette imports for the proxy endpoint
from starlette.requests import Request
from starlette.responses import Response, StreamingResponse
import httpx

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


class PlaylistItem(BaseModel):
  filename: str
  current: Optional[bool] = None
  playing: Optional[bool] = None
  title: Optional[str] = None


# --- Lifespan Context for Shared State ---
@dataclass
class AppContext:
  api_client: DabApiClient
  mpv_process: Optional[asyncio.subprocess.Process] = None
  ipc_reader: Optional[asyncio.StreamReader] = None
  ipc_writer: Optional[asyncio.StreamWriter] = None
  ipc_reader_task: Optional[asyncio.Task] = None
  # Shared state for IPC communication
  ipc_globals: dict = field(
    default_factory=lambda: {
      "request_counter": 0,
      "responses": {},
    }
  )
  # Store the port for proxy URLs
  port: int = 8000


# Global variable to store the port
GLOBAL_PORT = 8000


# --- IPC Background Task ---
async def ipc_reader_task(reader: asyncio.StreamReader, ipc_globals: dict):
  """A background task that reads all messages from mpv and sorts them."""
  while not reader.at_eof():
    try:
      response_raw = await reader.readline()
      if not response_raw:
        if reader.at_eof():
          print("MPV IPC connection closed.")
          break
        continue

      response = json.loads(response_raw)
      # Store responses for commands that expect a reply
      if "request_id" in response and response.get("error") == "success":
        ipc_globals["responses"][response["request_id"]] = response
      # We could also handle events here if needed in the future
    except (json.JSONDecodeError, UnicodeDecodeError):
      # print(f"Ignoring malformed JSON from mpv: {response_raw}")
      continue
    except ConnectionResetError:
      print("MPV IPC connection was reset.")
      break


# --- Argument Parsing ---
parser = argparse.ArgumentParser(description="MCP service for DAB Music API")
parser.add_argument(
  "--port",
  type=int,
  default=8000,
  help="Port for the MCP service to run on.",
)
args = parser.parse_args()

# Set the global port
GLOBAL_PORT = args.port


# --- Lifespan Management ---
@asynccontextmanager
async def app_lifespan(server: FastMCP) -> AsyncIterator[AppContext]:
  """Manage mpv lifecycle and IPC connection."""
  tmpdir = tempfile.gettempdir()
  ipc_socket_path = os.path.join(tmpdir, f"mpv-socket-{os.getpid()}")

  context = AppContext(api_client=DabApiClient(), port=GLOBAL_PORT)

  try:
    context.mpv_process = await asyncio.create_subprocess_exec(
      "mpv",
      "--idle",
      f"--input-ipc-server={ipc_socket_path}",
      stdout=asyncio.subprocess.DEVNULL,
      stderr=asyncio.subprocess.DEVNULL,
    )

    for _ in range(20):
      if os.path.exists(ipc_socket_path):
        break
      await asyncio.sleep(0.1)
    else:
      raise RuntimeError(f"mpv IPC socket not found at {ipc_socket_path}")

    context.ipc_reader, context.ipc_writer = await asyncio.open_unix_connection(
      ipc_socket_path
    )
    context.ipc_reader_task = asyncio.create_task(
      ipc_reader_task(context.ipc_reader, context.ipc_globals)
    )

    print(f"DabMusicService started, connected to mpv IPC at {ipc_socket_path}")
    yield context

  finally:
    print("Stopping DabMusicService... (start finally block)")

    # Create a list of cleanup tasks to run concurrently with timeout
    cleanup_tasks = []

    # 1. Cancel the reader task
    if context.ipc_reader_task:
      print("Cancelling ipc_reader_task...")
      context.ipc_reader_task.cancel()

    # 2. Send quit command to mpv
    async def quit_mpv():
      if context.ipc_writer and not context.ipc_writer.is_closing():
        try:
          print("Sending quit command to mpv...")
          context.ipc_writer.write(b'{ "command": ["quit"] }\n')
          await context.ipc_writer.drain()
          print("Quit command sent.")
        except (BrokenPipeError, ConnectionResetError):
          print("BrokenPipeError/ConnectionResetError when sending quit.")
          pass

    cleanup_tasks.append(quit_mpv())

    # 3. Wait for mpv process to exit
    async def wait_mpv_exit():
      if context.mpv_process and context.mpv_process.returncode is None:
        try:
          print("Waiting for mpv process to exit...")
          await context.mpv_process.wait()
          print("mpv process exited.")
        except Exception as e:
          print(f"Error waiting for mpv process: {e}")
          if context.mpv_process and context.mpv_process.returncode is None:
            print("Force killing mpv process...")
            context.mpv_process.kill()
            await context.mpv_process.wait()

    cleanup_tasks.append(wait_mpv_exit())

    # 4. Wait for reader task to finish
    async def wait_reader_task():
      if context.ipc_reader_task:
        try:
          await context.ipc_reader_task
          print("ipc_reader_task finished.")
        except asyncio.CancelledError:
          print("ipc_reader_task cancelled as expected.")

    cleanup_tasks.append(wait_reader_task())

    # Run all cleanup tasks concurrently with a timeout
    try:
      await asyncio.wait_for(asyncio.gather(*cleanup_tasks, return_exceptions=True), timeout=2.0)
    except asyncio.TimeoutError:
      print("Cleanup timed out, forcing shutdown...")

    # 5. Close streams
    if context.ipc_writer:
      print("Closing ipc_writer...")
      context.ipc_writer.close()
      print("ipc_writer closed.")

    # 6. Clean up socket file
    if os.path.exists(ipc_socket_path):
      print(f"Removing socket file: {ipc_socket_path}...")
      try:
        os.remove(ipc_socket_path)
        print("Socket file removed.")
      except OSError as e:
        print(f"Error removing socket file: {e}")

    print("DabMusicService stopped. (end finally block)")


# --- Server Initialization ---
mcp = FastMCP(
  name="dab-music-player",
  instructions="Play music from DAB API using mpv, with playlist controls.",
  lifespan=app_lifespan,
  port=args.port,  # Set the port from command line arguments
)


# --- Proxy Audio Endpoint ---
@mcp.custom_route("/proxy_audio", methods=["GET"])
async def proxy_audio(request: Request):
  # Extract track_id from query parameters
  track_id = request.query_params.get("track_id")
  if not track_id:
    return Response(status_code=400, content="Missing track_id parameter.")

  # Create a new DabApiClient for this request
  api_client = DabApiClient()

  stream_url = await api_client.get_stream_url(track_id)
  if not stream_url:
    return Response(status_code=404, content="Stream URL not found.")

  async with httpx.AsyncClient() as client:
    try:
      # Stream the response from the original URL
      req = client.build_request("GET", stream_url)
      # Pass range headers if mpv sends them
      if "range" in request.headers:
        req.headers["Range"] = request.headers["Range"]

      r = await client.send(req, stream=True, follow_redirects=True)
      r.raise_for_status()

      # Prepare headers for the proxy response
      headers = {
        "Content-Type": r.headers.get("Content-Type"),
        "Accept-Ranges": r.headers.get("Accept-Ranges"),
        "Content-Length": r.headers.get("Content-Length"),  # Important for mpv
        # Add other headers as needed
      }
      # If it's a range request, status code might be 206
      status_code = r.status_code

      return StreamingResponse(
        r.aiter_bytes(), headers=headers, status_code=status_code
      )
    except httpx.HTTPStatusError as e:
      return Response(
        status_code=e.response.status_code,
        content=f"HTTP error: {e.response.status_code}",
      )
    except httpx.RequestError as e:
      return Response(status_code=500, content=f"Request error: {e}")


# --- IPC Helpers ---
async def send_mpv_command(
  ctx: Context, command: list, expect_reply: bool = False
) -> Optional[dict]:
  """Sends a command to the mpv IPC socket, optionally waiting for a reply."""
  app_context = ctx.request_context.lifespan_context
  writer = app_context.ipc_writer
  if not writer or writer.is_closing():
    await ctx.error("mpv IPC connection not available.")
    return None

  ipc_globals = app_context.ipc_globals
  ipc_globals["request_counter"] += 1
  request_id = ipc_globals["request_counter"]

  cmd_payload = {"command": command, "request_id": request_id}
  message = json.dumps(cmd_payload) + "\n"

  try:
    writer.write(message.encode("utf-8"))
    await writer.drain()
  except (BrokenPipeError, ConnectionResetError) as e:
    await ctx.error(f"Failed to send command to mpv: {e}")
    return None

  if expect_reply:
    for _ in range(20):  # Wait up to 2 seconds for a reply
      if request_id in ipc_globals["responses"]:
        return ipc_globals["responses"].pop(request_id)
      await asyncio.sleep(0.1)
    await ctx.error(f"Timeout waiting for reply to command: {command}")
    return None
  return {"result": "success"}  # Fire-and-forget success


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
      )  # Fixed: was PlaylistItem
    elif item.type == "artist":
      results.append(
        SearchResultItem(id=item.id, type="artist", title=item.name, artist=item.name)
      )
  await ctx.info(f"Found {len(results)} results for '{query}' ({type}).")
  return results


async def _play_track_ids(
  ctx: Context[None, AppContext],
  track_ids: List[str],
  mode: Literal["replace", "append"],
):
  """Loads a list of track IDs into mpv, replacing the queue or appending to it, using the proxy."""
  if not track_ids:
    await ctx.error("No track IDs to play.")
    return

  port = ctx.request_context.lifespan_context.port

  for i, track_id in enumerate(track_ids):
    proxy_url = f"http://127.0.0.1:{port}/proxy_audio?track_id={track_id}"
    # If replacing, the first track uses 'replace', subsequent tracks use 'append'.
    # If appending, all tracks use 'append'.
    play_mode = "replace" if i == 0 and mode == "replace" else "append"
    await send_mpv_command(ctx, ["loadfile", proxy_url, play_mode])

  await ctx.info(f"Sent {len(track_ids)} tracks to mpv via proxy in '{mode}' mode.")


@mcp.tool()
async def play_song(
  ctx: Context[None, AppContext], track_id: str, add_to_queue: bool = False
):
  """Play a single song by its ID, or add it to the queue."""
  mode = "append" if add_to_queue else "replace"
  await _play_track_ids(ctx, [track_id], mode=mode)


@mcp.tool()
async def play_album(
  ctx: Context[None, AppContext], album_id: str, add_to_queue: bool = False
):
  """Play an entire album by its ID, or add it to the queue."""
  api_client = ctx.request_context.lifespan_context.api_client
  album = await api_client.get_album(album_id)
  if not album or not album.tracks:
    await ctx.error(f"Could not find tracks for album {album_id}")
    return

  track_ids = [track.id for track in album.tracks]
  if not track_ids:
    await ctx.error(f"Could not get track IDs for any tracks in album {album_id}")
    return

  mode = "append" if add_to_queue else "replace"
  await ctx.info(f"Found {len(track_ids)} tracks for album '{album.title}'.")
  await _play_track_ids(ctx, track_ids, mode=mode)


@mcp.tool()
async def play_with_query(
  ctx: Context[None, AppContext], query: str, add_to_queue: bool = False
):
  """Intelligently search and play music, or add it to the queue."""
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

  mode = "append" if add_to_queue else "replace"

  if best_type == "track":
    await ctx.info(f"Playing track: {best_result.title} by {best_result.artist}")
    await _play_track_ids(ctx, [best_result.id], mode=mode)
  elif best_type == "album":
    await ctx.info(f"Playing album: {best_result.title} by {best_result.artist}")
    album = await api_client.get_album(best_result.id)
    if album and album.tracks:
      track_ids = [track.id for track in album.tracks]
      if track_ids:
        await ctx.info(f"Found {len(track_ids)} tracks in album. Starting playback.")
        await _play_track_ids(ctx, track_ids, mode=mode)
      else:
        await ctx.error("Could not get track IDs for album tracks")
    else:
      await ctx.error(f"Could not fetch album details for {best_result.id}")
  elif best_type == "artist":
    await ctx.info(f"Playing top tracks for artist: {best_result.name}")
    track_search = await api_client.search(best_result.name, "track")
    if track_search.results:
      track_ids = []
      for track in track_search.results[:10]:
        if best_result.name.lower() in track.artist.lower():
          track_ids.append(track.id)
      if track_ids:
        await ctx.info(
          f"Found {len(track_ids)} tracks for {best_result.name}. Starting playback."
        )
        await _play_track_ids(ctx, track_ids, mode=mode)
      else:
        await ctx.error(f"Could not get track IDs for any tracks by {best_result.name}")
    else:
      await ctx.error(f"Could not find tracks for artist {best_result.name}")


# --- Playback and Playlist Tools ---


@mcp.tool()
async def seek(
  ctx: Context[None, AppContext],
  value: float,
  mode: Literal["relative", "absolute"] = "relative",
  is_percent: bool = False,
):
  """
  Seek to a specific position in the media.

  Args:
      value: The amount to seek. Can be positive or negative.
      mode: 'relative' seeks from the current position. 'absolute' seeks from the beginning.
      is_percent: If true, 'value' is treated as a percentage instead of seconds.
  """
  seek_mode = f"{mode}{'-percent' if is_percent else ''}"
  await send_mpv_command(ctx, ["seek", value, seek_mode])
  await ctx.info(f"Seeking {value}{'%' if is_percent else 's'} ({mode}).")


@mcp.tool()
async def revert_seek(ctx: Context[None, AppContext], mark: bool = False):
  """
  Undo the last seek operation or mark a position to return to.

  Args:
      mark: If true, marks the current position to be returned to later.
  """
  if mark:
    await send_mpv_command(ctx, ["revert-seek", "mark"])
    await ctx.info("Current position marked for later return.")
  else:
    await send_mpv_command(ctx, ["revert-seek"])
    await ctx.info("Reverted to previous playback position.")


@mcp.tool()
async def frame_step(ctx: Context[None, AppContext], frames: int = 1):
  """
  Step forward by a number of frames (for video).
  """
  await send_mpv_command(ctx, ["frame-step", frames])
  await ctx.info(f"Stepped forward {frames} frame(s).")


@mcp.tool()
async def frame_back_step(ctx: Context[None, AppContext]):
  """
  Step backward by one frame (for video).
  """
  await send_mpv_command(ctx, ["frame-back-step"])
  await ctx.info("Stepped back one frame.")


@mcp.tool()
async def pause(ctx: Context[None, AppContext]):
  """Pause the currently playing music."""
  await send_mpv_command(ctx, ["set_property", "pause", True])
  await ctx.info("Playback paused.")


@mcp.tool()
async def resume(ctx: Context[None, AppContext]):
  """Resume the currently playing music."""
  await send_mpv_command(ctx, ["set_property", "pause", False])
  await ctx.info("Playback resumed.")


@mcp.tool()
async def stop(ctx: Context[None, AppContext], keep_playlist: bool = False):
  """
  Stop the currently playing music.

  Args:
      keep_playlist: If true, the current playlist is not cleared.
  """
  if keep_playlist:
    await send_mpv_command(ctx, ["stop", "keep-playlist"])
    await ctx.info("Playback stopped; playlist preserved.")
  else:
    await send_mpv_command(ctx, ["stop"])
    await ctx.info("Playback stopped and playlist cleared.")


@mcp.tool()
async def get_playlist(ctx: Context[None, AppContext]) -> List[PlaylistItem]:
  """Get the current playlist."""
  response = await send_mpv_command(
    ctx, ["get_property", "playlist"], expect_reply=True
  )
  if response and response.get("data"):
    playlist_data = response["data"]
    return [PlaylistItem(**item) for item in playlist_data]
  return []


@mcp.tool()
async def next_track(ctx: Context[None, AppContext], force: bool = False):
  """Play the next track in the queue."""
  command = ["playlist-next", "force"] if force else ["playlist-next", "weak"]
  await send_mpv_command(ctx, command)
  await ctx.info("Playing next track.")


@mcp.tool()
async def previous_track(ctx: Context[None, AppContext], force: bool = False):
  """Play the previous track in the queue."""
  command = ["playlist-prev", "force"] if force else ["playlist-prev", "weak"]
  await send_mpv_command(ctx, command)
  await ctx.info("Playing previous track.")


@mcp.tool()
async def shuffle_playlist(ctx: Context[None, AppContext]):
  """Shuffle the current playlist."""
  await send_mpv_command(ctx, ["playlist-shuffle"])
  await ctx.info("Playlist shuffled.")


@mcp.tool()
async def unshuffle_playlist(ctx: Context[None, AppContext]):
  """Unshuffle the current playlist."""
  await send_mpv_command(ctx, ["playlist-unshuffle"])
  await ctx.info("Playlist unshuffled.")


@mcp.tool()
async def clear_playlist(ctx: Context[None, AppContext]):
  """Clear the current playlist."""
  await send_mpv_command(ctx, ["playlist-clear"])
  await ctx.info("Playlist cleared.")


@mcp.tool()
async def remove_from_playlist(ctx: Context[None, AppContext], index: str):
  """Remove a track from the playlist by its index or 'current'."""
  # The command requires an integer or "current", so we validate.
  if index.lower() != "current" and not index.isdigit():
    await ctx.error("Index must be a number or the word 'current'.")
    return

  # mpv uses 0-based indexing, but we can accept 1-based from user and convert.
  # For simplicity, we'll assume 0-based for now.
  await send_mpv_command(ctx, ["playlist-remove", index])
  await ctx.info(f"Removed track at index {index} from playlist.")


@mcp.tool()
async def move_in_playlist(
  ctx: Context[None, AppContext], from_index: int, to_index: int
):
  """Move a track within the playlist."""
  await send_mpv_command(ctx, ["playlist-move", from_index, to_index])
  await ctx.info(f"Moved track from index {from_index} to {to_index}.")


@mcp.tool()
async def play_from_playlist(ctx: Context[None, AppContext], index: str):
  """Play a track from the playlist by its index or 'current'/'none'."""
  if index.lower() not in ["current", "none"] and not index.isdigit():
    await ctx.error("Index must be a number or 'current' or 'none'.")
    return
  await send_mpv_command(ctx, ["playlist-play-index", index])
  await ctx.info(f"Playing track at index {index} from playlist.")


# --- Main Execution ---
def main():
    """Entry point for the direct execution server."""
    # Use the original FastMCP run method with better signal handling
    
    # Set up signal handlers for immediate shutdown
    def handle_shutdown(signum=None, frame=None):
        print(f"\nShutdown signal received (signal {signum}), forcing exit...")
        # Force immediate exit to avoid hanging
        import sys
        sys.exit(0)
    
    signal.signal(signal.SIGINT, handle_shutdown)
    signal.signal(signal.SIGTERM, handle_shutdown)
    
    try:
        mcp.run(transport="streamable-http")
    except KeyboardInterrupt:
        print("\nKeyboard interrupt received, shutting down...")
        handle_shutdown()


if __name__ == "__main__":
    main()

