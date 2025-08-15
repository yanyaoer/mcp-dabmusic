import argparse
import functools
import logging
import os
import signal
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Literal

# Use the high-level FastMCP server and Pydantic for models
from mcp.server.fastmcp import Context
from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel

# Starlette imports for the proxy endpoint
from starlette.requests import Request
from starlette.responses import RedirectResponse
from starlette.responses import Response

from mcp_dabmusic.dab_api import DabApiClient
from mcp_dabmusic.player import get_player
from mcp_dabmusic.player import shutdown_player

# --- Logging Configuration ---
logger = logging.getLogger(__name__)


def setup_logging(log_level: str = "INFO", log_file: str = "mcp_dabmusic.log"):
    """Setup logging configuration with configurable level and file."""
    level = getattr(logging, log_level.upper(), logging.INFO)

    # Create formatter
    formatter = logging.Formatter("%(asctime)s - %(name)s - %(levelname)s - %(message)s")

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
    album: str | None = None


class OperationResult(BaseModel):
    status: str  # "success" | "error"
    message: str
    data: dict | None = None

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
    port: int = 8000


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
    """Manage application lifecycle and initialize player."""
    context = AppContext(api_client=DabApiClient(), port=args.port)

    try:
        # Initialize the global player instance
        await get_player(port=args.port)
        logger.info("DabMusicService started with MPV player")
        yield context

    finally:
        logger.info("Stopping DabMusicService...")
        try:
            await shutdown_player()
        except Exception as e:
            logger.error(f"Error during player shutdown: {e}")
        logger.info("DabMusicService stopped")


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
    return RedirectResponse(url=stream_url, status_code=302)


# --- IPC Helpers ---
def with_error_handling(func):
    """Decorator to handle common exceptions and return OperationResult."""

    @functools.wraps(func)
    async def wrapper(*args, **kwargs):
        try:
            return await func(*args, **kwargs)
        except Exception as e:
            # Extract function name for error context
            func_name = func.__name__.replace("_", " ")
            return OperationResult.error(f"Failed to {func_name}: {e!s}")

    # Ensure the wrapper has the correct name and other attributes
    wrapper.__name__ = func.__name__
    wrapper.__qualname__ = func.__qualname__
    return wrapper


# --- Helper Functions ---
@mcp.tool()
async def search(ctx: Context[None, AppContext], query: str, type: str) -> list[SearchResultItem]:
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
    await ctx.info(f"API returned {len(search_response.results)} results for '{query}' ({type})")

    # Convert search results with a mapping function
    def convert_item(item):
        base = {"id": item.id, "type": item.type}
        if item.type == "track":
            return SearchResultItem(
                **base, title=item.title, artist=item.artist, album=item.album_title
            )
        if item.type == "album":
            return SearchResultItem(**base, title=item.title, artist=item.artist)
        if item.type == "artist":
            return SearchResultItem(**base, title=item.name, artist=item.name)
        return None  # This should not happen with valid data

    results = [convert_item(item) for item in search_response.results]
    await ctx.info(f"Found {len(results)} results for '{query}' ({type}).")
    return results


def get_search_strategy(query: str) -> list[str]:
    """Determine search order based on query keywords."""
    query_lower = query.lower()
    album_keywords = ["album", "lp", "ep", "soundtrack", "ost"]
    artist_keywords = ["by", "from", "artist", "band", "singer"]

    if any(keyword in query_lower for keyword in album_keywords):
        return ["album", "track", "artist"]
    if any(keyword in query_lower for keyword in artist_keywords):
        return ["artist", "album", "track"]
    return ["track", "album", "artist"]


async def _play_track_ids(
    ctx: Context[None, AppContext],
    track_ids: list[str],
    mode: Literal["replace", "append"],
):
    """Loads a list of track IDs into the player using proxy URLs."""
    if not track_ids:
        await ctx.error("No track IDs to play.")
        return

    player = await get_player()
    port = ctx.request_context.lifespan_context.port

    # Generate proxy URLs for all tracks
    proxy_urls = [
        f"http://127.0.0.1:{port}/proxy_audio?track_id={track_id}" for track_id in track_ids
    ]

    # Load tracks into player
    success = await player.load_tracks(proxy_urls, mode=mode)

    if success:
        await ctx.info(f"Loaded {len(track_ids)} tracks into player in '{mode}' mode.")
    else:
        await ctx.error("Failed to load tracks into player.")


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
    """Play an entire album by its ID, or add it to the queue.

    If the user wants to play the entire album, please find the album_id by
    search tool before."""
    api_client = ctx.request_context.lifespan_context.api_client
    album = await api_client.get_album(album_id)

    if not album or not album.tracks:
        return OperationResult.error(
            f"Could not find tracks for album {album_id}",
            album_id=album_id,
        )

    track_ids = [track.id for track in album.tracks]
    mode = "append" if add_to_queue else "replace"

    await ctx.info(f"Found {len(track_ids)} tracks for album '{album.title}'.")
    await _play_track_ids(ctx, track_ids, mode=mode)

    message = f"Album '{album.title}' {'added to queue' if add_to_queue else 'started playing'} ({len(track_ids)} tracks)"
    return OperationResult.success(
        message,
        album_id=album_id,
        album_title=album.title,
        track_count=len(track_ids),
        mode=mode,
    )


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
        return OperationResult.error(
            f"No results found for '{query}'", query=query, search_order=search_order
        )

    mode = "append" if add_to_queue else "replace"

    if best_type == "track":
        await ctx.info(f"Playing track: {best_result.title} by {best_result.artist}")
        await _play_track_ids(ctx, [best_result.id], mode=mode)
        message = f"Track '{best_result.title}' by {best_result.artist} {'added to queue' if add_to_queue else 'started playing'}"
        return OperationResult.success(
            message,
            query=query,
            result_type="track",
            track_id=best_result.id,
            title=best_result.title,
            artist=best_result.artist,
            mode=mode,
        )

    if best_type == "album":
        await ctx.info(f"Playing album: {best_result.title} by {best_result.artist}")
        album = await api_client.get_album(best_result.id)

        if not album or not album.tracks:
            return OperationResult.error(
                f"Could not fetch album details for {best_result.id}",
                query=query,
                album_id=best_result.id,
            )

        track_ids = [track.id for track in album.tracks]
        await ctx.info(f"Found {len(track_ids)} tracks in album.")
        await _play_track_ids(ctx, track_ids, mode=mode)

        message = f"Album '{best_result.title}' by {best_result.artist} {'added to queue' if add_to_queue else 'started playing'} ({len(track_ids)} tracks)"
        return OperationResult.success(
            message,
            query=query,
            result_type="album",
            album_id=best_result.id,
            title=best_result.title,
            artist=best_result.artist,
            track_count=len(track_ids),
            mode=mode,
        )

    if best_type == "artist":
        await ctx.info(f"Playing top tracks for artist: {best_result.name}")
        track_search = await api_client.search(best_result.name, "track")
        if not track_search.results:
            return OperationResult.error(
                f"Could not find tracks for artist {best_result.name}",
                query=query,
                artist_name=best_result.name,
            )

        track_ids = [
            track.id
            for track in track_search.results[:10]
            if best_result.name.lower() in track.artist.lower()
        ]
        if not track_ids:
            return OperationResult.error(
                f"Could not get track IDs for any tracks by {best_result.name}",
                query=query,
                artist_name=best_result.name,
            )

        await ctx.info(f"Found {len(track_ids)} tracks for {best_result.name}. Starting playback.")
        await _play_track_ids(ctx, track_ids, mode=mode)
        message = f"Top tracks for artist '{best_result.name}' {'added to queue' if add_to_queue else 'started playing'} ({len(track_ids)} tracks)"
        return OperationResult.success(
            message,
            query=query,
            result_type="artist",
            artist_name=best_result.name,
            track_count=len(track_ids),
            mode=mode,
        )

    # This should never be reached with valid data
    return OperationResult.error(f"Unknown result type: {best_type}", query=query)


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
    player = await get_player()
    success = await player.seek(value, mode, is_percent)
    if success:
        await ctx.info(f"Seeking {value}{'%' if is_percent else 's'} ({mode}).")
    else:
        await ctx.error("Failed to seek.")


@mcp.tool()
async def revert_seek(ctx: Context[None, AppContext], mark: bool = False):
    """
    Undo the last seek operation or mark a position to return to.

    Args:
        mark: If true, marks the current position to be returned to later.
    """
    player = await get_player()
    success = await player.revert_seek(mark)
    if success:
        if mark:
            await ctx.info("Current position marked for later return.")
        else:
            await ctx.info("Reverted to previous playback position.")
    else:
        await ctx.error("Failed to revert seek.")


@mcp.tool()
async def frame_step(ctx: Context[None, AppContext], frames: int = 1):
    """
    Step forward by a number of frames (for video).
    """
    player = await get_player()
    success = await player.frame_step(frames)
    if success:
        await ctx.info(f"Stepped forward {frames} frame(s).")
    else:
        await ctx.error("Failed to step frames.")


@mcp.tool()
async def frame_back_step(ctx: Context[None, AppContext]):
    """
    Step backward by one frame (for video).
    """
    player = await get_player()
    success = await player.frame_back_step()
    if success:
        await ctx.info("Stepped back one frame.")
    else:
        await ctx.error("Failed to step back.")


@mcp.tool()
async def pause(ctx: Context[None, AppContext]) -> OperationResult:
    """Pause the currently playing music."""
    try:
        player = await get_player()
        success = await player.pause()
        if success:
            await ctx.info("Playback paused.")
            return OperationResult.success("Playback paused")
        return OperationResult.error("Failed to pause playback")
    except Exception as e:
        return OperationResult.error(f"Failed to pause: {e!s}")


@mcp.tool()
async def resume(ctx: Context[None, AppContext]) -> OperationResult:
    """Resume the currently playing music."""
    try:
        player = await get_player()
        success = await player.resume()
        if success:
            await ctx.info("Playback resumed.")
            return OperationResult.success("Playback resumed")
        return OperationResult.error("Failed to resume playback")
    except Exception as e:
        return OperationResult.error(f"Failed to resume: {e!s}")


@mcp.tool()
@with_error_handling
async def stop(ctx: Context[None, AppContext], keep_playlist: bool = False) -> OperationResult:
    """
    Stop the currently playing music.

    Args:
        keep_playlist: If true, the current playlist is not cleared.
    """
    player = await get_player()
    success = await player.stop(keep_playlist=keep_playlist)

    if success:
        message = (
            "Playback stopped; playlist preserved"
            if keep_playlist
            else "Playback stopped and playlist cleared"
        )
        await ctx.info(message + ".")
        return OperationResult.success(message, keep_playlist=keep_playlist)
    return OperationResult.error("Failed to stop playback", keep_playlist=keep_playlist)


@mcp.tool()
async def get_playlist(ctx: Context[None, AppContext]):
    """Get the current playlist."""
    player = await get_player()
    playlist = await player.get_playlist()

    # Convert to dict format for MCP response
    return [
        {
            "filename": item.filename,
            "current": item.current,
            "playing": item.playing,
            "title": item.title,
        }
        for item in playlist
    ]


@mcp.tool()
@with_error_handling
async def next_track(ctx: Context[None, AppContext], force: bool = False) -> OperationResult:
    """Play the next track in the queue."""
    player = await get_player()
    success = await player.next_track(force=force)
    if success:
        await ctx.info("Playing next track.")
        return OperationResult.success("Switched to next track", force=force)
    return OperationResult.error("Failed to switch to next track", force=force)


@mcp.tool()
@with_error_handling
async def previous_track(ctx: Context[None, AppContext], force: bool = False) -> OperationResult:
    """Play the previous track in the queue."""
    player = await get_player()
    success = await player.previous_track(force=force)
    if success:
        await ctx.info("Playing previous track.")
        return OperationResult.success("Switched to previous track", force=force)
    return OperationResult.error("Failed to switch to previous track", force=force)


@mcp.tool()
@with_error_handling
async def shuffle_playlist(ctx: Context[None, AppContext]) -> OperationResult:
    """Shuffle the current playlist."""
    player = await get_player()
    success = await player.shuffle_playlist()
    if success:
        await ctx.info("Playlist shuffled.")
        return OperationResult.success("Playlist shuffled")
    return OperationResult.error("Failed to shuffle playlist")


@mcp.tool()
@with_error_handling
async def unshuffle_playlist(ctx: Context[None, AppContext]) -> OperationResult:
    """Unshuffle the current playlist."""
    player = await get_player()
    success = await player.unshuffle_playlist()
    if success:
        await ctx.info("Playlist unshuffled.")
        return OperationResult.success("Playlist unshuffled")
    return OperationResult.error("Failed to unshuffle playlist")


@mcp.tool()
async def clear_playlist(ctx: Context[None, AppContext]) -> OperationResult:
    """Clear the current playlist."""
    try:
        player = await get_player()
        success = await player.clear_playlist()
        if success:
            await ctx.info("Playlist cleared.")
            return OperationResult.success("Playlist cleared")
        return OperationResult.error("Failed to clear playlist")
    except Exception as e:
        return OperationResult.error(f"Failed to clear playlist: {e!s}")


@mcp.tool()
@with_error_handling
async def remove_from_playlist(ctx: Context[None, AppContext], index: str) -> OperationResult:
    """Remove a track from the playlist by its index or 'current'."""
    player = await get_player()
    success = await player.remove_from_playlist(index)

    if success:
        await ctx.info(f"Removed track at index {index} from playlist.")
        return OperationResult.success(f"Removed track at index {index} from playlist", index=index)
    return OperationResult.error(f"Failed to remove track at index {index}", index=index)


@mcp.tool()
@with_error_handling
async def move_in_playlist(
    ctx: Context[None, AppContext], from_index: int, to_index: int
) -> OperationResult:
    """Move a track within the playlist."""
    player = await get_player()
    success = await player.move_in_playlist(from_index, to_index)

    if success:
        await ctx.info(f"Moved track from index {from_index} to {to_index}.")
        return OperationResult.success(
            f"Moved track from index {from_index} to {to_index}",
            from_index=from_index,
            to_index=to_index,
        )
    return OperationResult.error(
        f"Failed to move track from {from_index} to {to_index}",
        from_index=from_index,
        to_index=to_index,
    )


@mcp.tool()
@with_error_handling
async def play_from_playlist(ctx: Context[None, AppContext], index: str) -> OperationResult:
    """Play a track from the playlist by its index or 'current'/'none'."""
    player = await get_player()
    success = await player.play_from_playlist(index)

    if success:
        await ctx.info(f"Playing track at index {index} from playlist.")
        return OperationResult.success(f"Playing track at index {index} from playlist", index=index)
    return OperationResult.error(f"Failed to play track at index {index}", index=index)


@mcp.tool()
@with_error_handling
async def graceful_shutdown(ctx: Context[None, AppContext]) -> OperationResult:
    """Gracefully shutdown the player and its connections."""
    try:
        await ctx.info("Initiating graceful shutdown of player...")
        await shutdown_player()
        return OperationResult.success("Graceful shutdown completed successfully")
    except Exception as e:
        return OperationResult.error(f"Error during graceful shutdown: {e!s}")


# --- Main Execution ---
def main():
    """Entry point for the direct execution server."""
    # Use the original FastMCP run method with better signal handling

    # Set up signal handlers for immediate shutdown
    def handle_shutdown(signum=None, frame=None):
        logger.info(f"Shutdown signal received (signal {signum}), forcing exit...")
        # Force immediate exit to avoid hanging
        os._exit(9)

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
