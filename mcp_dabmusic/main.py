import argparse
import asyncio
import os
import json
import tempfile
import signal
import logging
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

# --- Logging Configuration ---
logger = logging.getLogger(__name__)

def setup_logging(log_level: str = "INFO", log_file: str = "mcp_dabmusic.log"):
  """Setup logging configuration with configurable level and file."""
  level = getattr(logging, log_level.upper(), logging.INFO)
  
  # Create formatter
  formatter = logging.Formatter(
    '%(asctime)s - %(name)s - %(levelname)s - %(message)s'
  )
  
  # Configure root logger
  root_logger = logging.getLogger()
  root_logger.setLevel(level)
  
  # Clear existing handlers
  root_logger.handlers.clear()
  
  # Console handler
  console_handler = logging.StreamHandler()
  console_handler.setFormatter(formatter)
  root_logger.addHandler(console_handler)
  
  # File handler
  file_handler = logging.FileHandler(log_file)
  file_handler.setFormatter(formatter)
  root_logger.addHandler(file_handler)

# Initialize logging with environment variable support
log_level = os.getenv("LOG_LEVEL", "INFO")
log_file = os.getenv("LOG_FILE", "mcp_dabmusic.log")
setup_logging(log_level, log_file)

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


class OperationResult(BaseModel):
  status: str  # "success" | "error"
  message: str
  data: Optional[dict] = None

  @classmethod
  def success(cls, message: str, **data) -> "OperationResult":
    result = cls(status="success", message=message, data=data or None)
    logger.info(f"Operation succeeded: {message}", extra={"data": data})
    return result

  @classmethod
  def error(cls, message: str, **data) -> "OperationResult":
    result = cls(status="error", message=message, data=data or None)
    logger.error(f"Operation failed: {message}", extra={"data": data})
    return result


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


# --- IPC Background Task ---
async def ipc_reader_task(reader: asyncio.StreamReader, ipc_globals: dict):
  """A background task that reads all messages from mpv and sorts them."""
  while not reader.at_eof():
    try:
      response_raw = await reader.readline()
      if not response_raw:
        if reader.at_eof():
          logger.info("MPV IPC connection closed")
          break
        continue

      response = json.loads(response_raw)
      # Store responses for commands that expect a reply
      if "request_id" in response and response.get("error") == "success":
        ipc_globals["responses"][response["request_id"]] = response
        logger.debug(f"Stored IPC response for request {response['request_id']}")
      # We could also handle events here if needed in the future
    except (json.JSONDecodeError, UnicodeDecodeError):
      logger.debug(f"Ignoring malformed JSON from mpv: {response_raw}")
      continue
    except ConnectionResetError:
      logger.warning("MPV IPC connection was reset")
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

  context = AppContext(api_client=DabApiClient(), port=args.port)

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

    logger.info(f"DabMusicService started, connected to mpv IPC at {ipc_socket_path}")
    yield context

  finally:
    logger.info("Stopping DabMusicService... (start finally block)")

    # Create a list of cleanup tasks to run concurrently with timeout
    cleanup_tasks = []

    # 1. Cancel the reader task
    if context.ipc_reader_task:
      logger.info("Cancelling ipc_reader_task...")
      context.ipc_reader_task.cancel()

    # 2. Send quit command to mpv
    async def quit_mpv():
      if context.ipc_writer and not context.ipc_writer.is_closing():
        try:
          logger.info("Sending quit command to mpv...")
          context.ipc_writer.write(b'{ "command": ["quit"] }\n')
          await context.ipc_writer.drain()
          logger.info("Quit command sent")
        except (BrokenPipeError, ConnectionResetError):
          logger.debug("BrokenPipeError/ConnectionResetError when sending quit")
          pass

    cleanup_tasks.append(quit_mpv())

    # 3. Wait for mpv process to exit
    async def wait_mpv_exit():
      if context.mpv_process and context.mpv_process.returncode is None:
        try:
          logger.info("Waiting for mpv process to exit...")
          await context.mpv_process.wait()
          logger.info("mpv process exited")
        except Exception as e:
          logger.error(f"Error waiting for mpv process: {e}")
          if context.mpv_process and context.mpv_process.returncode is None:
            logger.warning("Force killing mpv process...")
            context.mpv_process.kill()
            await context.mpv_process.wait()

    cleanup_tasks.append(wait_mpv_exit())

    # 4. Wait for reader task to finish
    async def wait_reader_task():
      if context.ipc_reader_task:
        try:
          await context.ipc_reader_task
          logger.info("ipc_reader_task finished")
        except asyncio.CancelledError:
          logger.debug("ipc_reader_task cancelled as expected")

    cleanup_tasks.append(wait_reader_task())

    # Run all cleanup tasks concurrently with a timeout
    try:
      await asyncio.wait_for(
        asyncio.gather(*cleanup_tasks, return_exceptions=True), timeout=2.0
      )
    except asyncio.TimeoutError:
      logger.warning("Cleanup timed out, forcing shutdown...")

    # 5. Close streams
    if context.ipc_writer:
      logger.info("Closing ipc_writer...")
      context.ipc_writer.close()
      logger.info("ipc_writer closed")

    # 6. Clean up socket file
    if os.path.exists(ipc_socket_path):
      logger.info(f"Removing socket file: {ipc_socket_path}...")
      try:
        os.remove(ipc_socket_path)
        logger.info("Socket file removed")
      except OSError as e:
        logger.error(f"Error removing socket file: {e}")

    logger.info("DabMusicService stopped (end finally block)")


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

  # Return 302 redirect to the actual stream URL
  from starlette.responses import RedirectResponse

  return RedirectResponse(url=stream_url, status_code=302)


# --- IPC Helpers ---
def with_error_handling(func):
  """Decorator to handle common exceptions and return OperationResult."""
  import functools

  @functools.wraps(func)
  async def wrapper(*args, **kwargs):
    try:
      return await func(*args, **kwargs)
    except Exception as e:
      # Extract function name for error context
      func_name = func.__name__.replace("_", " ")
      return OperationResult.error(f"Failed to {func_name}: {str(e)}")

  # Ensure the wrapper has the correct name and other attributes
  wrapper.__name__ = func.__name__
  wrapper.__qualname__ = func.__qualname__
  return wrapper


async def send_mpv_command(
  ctx: Context, command: list, expect_reply: bool = False
) -> Optional[dict]:
  """Sends a command to the mpv IPC socket, optionally waiting for a reply."""
  app_context = ctx.request_context.lifespan_context
  writer = app_context.ipc_writer
  if not writer or writer.is_closing():
    logger.error("mpv IPC connection not available")
    await ctx.error("mpv IPC connection not available.")
    return None

  ipc_globals = app_context.ipc_globals
  ipc_globals["request_counter"] += 1
  request_id = ipc_globals["request_counter"]

  cmd_payload = {"command": command, "request_id": request_id}
  message = json.dumps(cmd_payload) + "\n"

  logger.debug(f"Sending mpv command: {command} (id: {request_id})")
  
  try:
    writer.write(message.encode("utf-8"))
    await writer.drain()
  except (BrokenPipeError, ConnectionResetError) as e:
    logger.error(f"Failed to send command to mpv: {e}")
    await ctx.error(f"Failed to send command to mpv: {e}")
    return None

  if expect_reply:
    for _ in range(20):  # Wait up to 2 seconds for a reply
      if request_id in ipc_globals["responses"]:
        response = ipc_globals["responses"].pop(request_id)
        logger.debug(f"Received reply for command {command}: {response}")
        return response
      await asyncio.sleep(0.1)
    logger.warning(f"Timeout waiting for reply to command: {command}")
    await ctx.error(f"Timeout waiting for reply to command: {command}")
    return None
  return {"result": "success"}  # Fire-and-forget success


# --- Tool Definitions ---
@mcp.tool()
async def search(
  ctx: Context[None, AppContext], query: str, type: str
) -> List[SearchResultItem]:
  """Search for tracks, albums, or artists.
  
  LLM should preprocess the query to extract specific artist/album/track information:
  - Artist names should be cleaned and standardized
  - Album titles should be extracted from context
  - Track names should be separated from artist information
  - Consider common variations and alternative spellings
  """
  if type not in ["track", "album", "artist"]:
    await ctx.error("Invalid search type. Must be one of: track, album, artist")
    return []
  api_client = ctx.request_context.lifespan_context.api_client
  search_response = await api_client.search(query, type)
  await ctx.info(
    f"API returned {len(search_response.results)} results for '{query}' ({type})"
  )

  # Convert search results with a mapping function
  def convert_item(item):
    base = {"id": item.id, "type": item.type}
    if item.type == "track":
      return SearchResultItem(
        **base, title=item.title, artist=item.artist, album=item.album_title
      )
    elif item.type == "album":
      return SearchResultItem(**base, title=item.title, artist=item.artist)
    elif item.type == "artist":
      return SearchResultItem(**base, title=item.name, artist=item.name)

  results = [convert_item(item) for item in search_response.results]
  await ctx.info(f"Found {len(results)} results for '{query}' ({type}).")
  return results


def get_search_strategy(query: str) -> List[str]:
  """Determine search order based on query keywords."""
  query_lower = query.lower()
  album_keywords = ["album", "lp", "ep", "soundtrack", "ost"]
  artist_keywords = ["by", "from", "artist", "band", "singer"]

  if any(keyword in query_lower for keyword in album_keywords):
    return ["album", "track", "artist"]
  elif any(keyword in query_lower for keyword in artist_keywords):
    return ["artist", "album", "track"]
  else:
    return ["track", "album", "artist"]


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
@with_error_handling
async def play_song(
  ctx: Context[None, AppContext], track_id: str, add_to_queue: bool = False
) -> OperationResult:
  """Play a single song by its ID, or add it to the queue."""
  mode = "append" if add_to_queue else "replace"
  await _play_track_ids(ctx, [track_id], mode=mode)
  message = f"Song {'added to queue' if add_to_queue else 'started playing'}"
  return OperationResult.success(message, track_id=track_id, mode=mode)


@mcp.tool()
@with_error_handling
async def play_album(
  ctx: Context[None, AppContext], album_id: str, add_to_queue: bool = False
) -> OperationResult:
  """Play an entire album by its ID, or add it to the queue."""
  api_client = ctx.request_context.lifespan_context.api_client
  album = await api_client.get_album(album_id)
  if not album or not album.tracks:
    return OperationResult.error(f"Could not find tracks for album {album_id}", album_id=album_id)

  track_ids = [track.id for track in album.tracks]
  if not track_ids:
    return OperationResult.error(f"Could not get track IDs for any tracks in album {album_id}", 
                                album_id=album_id, album_title=album.title)

  mode = "append" if add_to_queue else "replace"
  await ctx.info(f"Found {len(track_ids)} tracks for album '{album.title}'.")
  await _play_track_ids(ctx, track_ids, mode=mode)

  message = f"Album '{album.title}' {'added to queue' if add_to_queue else 'started playing'} ({len(track_ids)} tracks)"
  return OperationResult.success(message, album_id=album_id, album_title=album.title, 
                                track_count=len(track_ids), mode=mode)


@mcp.tool()
@with_error_handling
async def play_with_query(
  ctx: Context[None, AppContext], query: str, add_to_queue: bool = False
) -> OperationResult:
  """Intelligently search and play music, or add it to the queue.
  
  LLM should preprocess the query to optimize music discovery:
  - Parse and separate artist, album, and track names from natural language
  - Handle phrases like "play X by Y", "album Z from artist A", "song B"
  - Normalize artist names (e.g., "The Beatles" vs "Beatles")
  - Extract album information from context clues
  - Consider synonyms and common abbreviations
  - Clean up punctuation and formatting inconsistencies
  
  The function uses intelligent search strategy based on query keywords to find
  the most relevant results across tracks, albums, and artists.
  """
  api_client = ctx.request_context.lifespan_context.api_client
  search_order = get_search_strategy(query)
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
    return OperationResult.error(f"No results found for '{query}'", query=query, search_order=search_order)

  mode = "append" if add_to_queue else "replace"

  if best_type == "track":
    await ctx.info(f"Playing track: {best_result.title} by {best_result.artist}")
    await _play_track_ids(ctx, [best_result.id], mode=mode)
    message = f"Track '{best_result.title}' by {best_result.artist} {'added to queue' if add_to_queue else 'started playing'}"
    return OperationResult.success(message, query=query, result_type="track", 
                                  track_id=best_result.id, title=best_result.title, 
                                  artist=best_result.artist, mode=mode)
    
  elif best_type == "album":
    await ctx.info(f"Playing album: {best_result.title} by {best_result.artist}")
    album = await api_client.get_album(best_result.id)
    if not album or not album.tracks:
      return OperationResult.error(f"Could not fetch album details for {best_result.id}", 
                                  query=query, album_id=best_result.id)
    
    track_ids = [track.id for track in album.tracks]
    if not track_ids:
      return OperationResult.error("Could not get track IDs for album tracks", 
                                  query=query, album_id=best_result.id)
    
    await ctx.info(f"Found {len(track_ids)} tracks in album. Starting playback.")
    await _play_track_ids(ctx, track_ids, mode=mode)
    message = f"Album '{best_result.title}' by {best_result.artist} {'added to queue' if add_to_queue else 'started playing'} ({len(track_ids)} tracks)"
    return OperationResult.success(message, query=query, result_type="album", 
                                  album_id=best_result.id, title=best_result.title, 
                                  artist=best_result.artist, track_count=len(track_ids), mode=mode)
    
  elif best_type == "artist":
    await ctx.info(f"Playing top tracks for artist: {best_result.name}")
    track_search = await api_client.search(best_result.name, "track")
    if not track_search.results:
      return OperationResult.error(f"Could not find tracks for artist {best_result.name}", 
                                  query=query, artist_name=best_result.name)
    
    track_ids = [track.id for track in track_search.results[:10] 
                if best_result.name.lower() in track.artist.lower()]
    if not track_ids:
      return OperationResult.error(f"Could not get track IDs for any tracks by {best_result.name}", 
                                  query=query, artist_name=best_result.name)
    
    await ctx.info(f"Found {len(track_ids)} tracks for {best_result.name}. Starting playback.")
    await _play_track_ids(ctx, track_ids, mode=mode)
    message = f"Top tracks for artist '{best_result.name}' {'added to queue' if add_to_queue else 'started playing'} ({len(track_ids)} tracks)"
    return OperationResult.success(message, query=query, result_type="artist", 
                                  artist_name=best_result.name, track_count=len(track_ids), mode=mode)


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
async def pause(ctx: Context[None, AppContext]) -> OperationResult:
  """Pause the currently playing music."""
  try:
    result = await send_mpv_command(ctx, ["set_property", "pause", True])
    if result:
      await ctx.info("Playback paused.")
      return OperationResult.success("Playback paused")
    else:
      return OperationResult.error("Failed to pause playback")
  except Exception as e:
    return OperationResult.error(f"Failed to pause: {str(e)}")


@mcp.tool()
async def resume(ctx: Context[None, AppContext]) -> OperationResult:
  """Resume the currently playing music."""
  try:
    result = await send_mpv_command(ctx, ["set_property", "pause", False])
    if result:
      await ctx.info("Playback resumed.")
      return OperationResult.success("Playback resumed")
    else:
      return OperationResult.error("Failed to resume playback")
  except Exception as e:
    return OperationResult.error(f"Failed to resume: {str(e)}")


@mcp.tool()
@with_error_handling
async def stop(
  ctx: Context[None, AppContext], keep_playlist: bool = False
) -> OperationResult:
  """
  Stop the currently playing music.

  Args:
      keep_playlist: If true, the current playlist is not cleared.
  """
  if keep_playlist:
    result = await send_mpv_command(ctx, ["stop", "keep-playlist"])
    message = "Playback stopped; playlist preserved"
  else:
    result = await send_mpv_command(ctx, ["stop"])
    message = "Playback stopped and playlist cleared"

  if result:
    await ctx.info(message + ".")
    return OperationResult.success(message, keep_playlist=keep_playlist)
  else:
    return OperationResult.error("Failed to stop playback", keep_playlist=keep_playlist)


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
@with_error_handling
async def next_track(
  ctx: Context[None, AppContext], force: bool = False
) -> OperationResult:
  """Play the next track in the queue."""
  command = ["playlist-next", "force"] if force else ["playlist-next", "weak"]
  result = await send_mpv_command(ctx, command)
  if result:
    await ctx.info("Playing next track.")
    return OperationResult.success("Switched to next track", force=force)
  else:
    return OperationResult.error("Failed to switch to next track", force=force)


@mcp.tool()
@with_error_handling
async def previous_track(
  ctx: Context[None, AppContext], force: bool = False
) -> OperationResult:
  """Play the previous track in the queue."""
  command = ["playlist-prev", "force"] if force else ["playlist-prev", "weak"]
  result = await send_mpv_command(ctx, command)
  if result:
    await ctx.info("Playing previous track.")
    return OperationResult.success("Switched to previous track", force=force)
  else:
    return OperationResult.error("Failed to switch to previous track", force=force)


@mcp.tool()
@with_error_handling
async def shuffle_playlist(ctx: Context[None, AppContext]) -> OperationResult:
  """Shuffle the current playlist."""
  result = await send_mpv_command(ctx, ["playlist-shuffle"])
  if result:
    await ctx.info("Playlist shuffled.")
    return OperationResult.success("Playlist shuffled")
  else:
    return OperationResult.error("Failed to shuffle playlist")


@mcp.tool()
@with_error_handling
async def unshuffle_playlist(ctx: Context[None, AppContext]) -> OperationResult:
  """Unshuffle the current playlist."""
  result = await send_mpv_command(ctx, ["playlist-unshuffle"])
  if result:
    await ctx.info("Playlist unshuffled.")
    return OperationResult.success("Playlist unshuffled")
  else:
    return OperationResult.error("Failed to unshuffle playlist")


@mcp.tool()
async def clear_playlist(ctx: Context[None, AppContext]) -> OperationResult:
  """Clear the current playlist."""
  try:
    result = await send_mpv_command(ctx, ["playlist-clear"])
    if result:
      await ctx.info("Playlist cleared.")
      return OperationResult.success("Playlist cleared")
    else:
      return OperationResult.error("Failed to clear playlist")
  except Exception as e:
    return OperationResult.error(f"Failed to clear playlist: {str(e)}")


@mcp.tool()
@with_error_handling
async def remove_from_playlist(
  ctx: Context[None, AppContext], index: str
) -> OperationResult:
  """Remove a track from the playlist by its index or 'current'."""
  # The command requires an integer or "current", so we validate.
  if index.lower() != "current" and not index.isdigit():
    return OperationResult.error("Index must be a number or the word 'current'", provided_index=index)

  result = await send_mpv_command(ctx, ["playlist-remove", index])
  if result:
    await ctx.info(f"Removed track at index {index} from playlist.")
    return OperationResult.success(f"Removed track at index {index} from playlist", index=index)
  else:
    return OperationResult.error(f"Failed to remove track at index {index}", index=index)


@mcp.tool()
@with_error_handling
async def move_in_playlist(
  ctx: Context[None, AppContext], from_index: int, to_index: int
) -> OperationResult:
  """Move a track within the playlist."""
  result = await send_mpv_command(ctx, ["playlist-move", from_index, to_index])
  if result:
    await ctx.info(f"Moved track from index {from_index} to {to_index}.")
    return OperationResult.success(f"Moved track from index {from_index} to {to_index}", 
                                  from_index=from_index, to_index=to_index)
  else:
    return OperationResult.error(f"Failed to move track from {from_index} to {to_index}", 
                                from_index=from_index, to_index=to_index)


@mcp.tool()
@with_error_handling
async def play_from_playlist(
  ctx: Context[None, AppContext], index: str
) -> OperationResult:
  """Play a track from the playlist by its index or 'current'/'none'."""
  if index.lower() not in ["current", "none"] and not index.isdigit():
    return OperationResult.error("Index must be a number or 'current' or 'none'", provided_index=index)

  result = await send_mpv_command(ctx, ["playlist-play-index", index])
  if result:
    await ctx.info(f"Playing track at index {index} from playlist.")
    return OperationResult.success(f"Playing track at index {index} from playlist", index=index)
  else:
    return OperationResult.error(f"Failed to play track at index {index}", index=index)


# --- Main Execution ---
def main():
  """Entry point for the direct execution server."""
  # Use the original FastMCP run method with better signal handling

  # Set up signal handlers for immediate shutdown
  def handle_shutdown(signum=None, frame=None):
    logger.info(f"Shutdown signal received (signal {signum}), forcing exit...")
    # Force immediate exit to avoid hanging
    os._exit(0)

  signal.signal(signal.SIGINT, handle_shutdown)
  signal.signal(signal.SIGTERM, handle_shutdown)

  try:
    logger.info("Starting MCP DAB Music service...")
    mcp.run(transport="streamable-http")
  except KeyboardInterrupt:
    logger.info("Keyboard interrupt received, shutting down...")
    handle_shutdown()


if __name__ == "__main__":
  main()
