"""
MPV Player management module for MCP DAB Music service.

This module provides a clean interface for mpv player control via IPC,
abstracting away the low-level IPC communication details from the MCP tools.
"""

import asyncio
import json
import logging
import os
import tempfile
from dataclasses import dataclass, field
from typing import Optional, List, Dict, Any

logger = logging.getLogger(__name__)


@dataclass
class PlayerGlobals:
    """Shared state for player IPC communication."""
    request_counter: int = 0
    responses: Dict[int, dict] = field(default_factory=dict)
    shutdown_requested: bool = False


@dataclass
class PlaylistItem:
    """Represents an item in the mpv playlist."""
    filename: str
    current: Optional[bool] = None
    playing: Optional[bool] = None
    title: Optional[str] = None


class MpvPlayer:
    """
    MPV player interface with IPC communication.
    
    Provides high-level methods for music playback control,
    hiding the complexity of Unix socket IPC communication.
    """

    def __init__(self, port: int = 8000):
        self.port = port
        self.process: Optional[asyncio.subprocess.Process] = None
        self.ipc_reader: Optional[asyncio.StreamReader] = None
        self.ipc_writer: Optional[asyncio.StreamWriter] = None
        self.ipc_reader_task: Optional[asyncio.Task] = None
        self.socket_path: Optional[str] = None
        self.globals = PlayerGlobals()

    async def start(self) -> None:
        """Start mpv process and establish IPC connection."""
        tmpdir = tempfile.gettempdir()
        self.socket_path = os.path.join(tmpdir, f"mpv-socket-{os.getpid()}")

        try:
            # Start mpv process
            self.process = await asyncio.create_subprocess_exec(
                "mpv",
                "--idle",
                f"--input-ipc-server={self.socket_path}",
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )

            # Wait for socket to be created
            for _ in range(20):
                if os.path.exists(self.socket_path):
                    break
                await asyncio.sleep(0.1)
            else:
                raise RuntimeError(f"mpv IPC socket not found at {self.socket_path}")

            # Connect to IPC socket
            self.ipc_reader, self.ipc_writer = await asyncio.open_unix_connection(
                self.socket_path
            )

            # Start background reader task
            self.ipc_reader_task = asyncio.create_task(
                self._ipc_reader_task()
            )

            logger.info(f"MPV player started with IPC at {self.socket_path}")

        except Exception as e:
            logger.error(f"Failed to start MPV player: {e}")
            await self.shutdown()
            raise

    async def _ipc_reader_task(self) -> None:
        """Background task that reads all messages from mpv IPC."""
        try:
            while (
                self.ipc_reader 
                and not self.ipc_reader.at_eof() 
                and not self.globals.shutdown_requested
            ):
                try:
                    response_raw = await self.ipc_reader.readline()
                    if not response_raw:
                        if self.ipc_reader.at_eof():
                            logger.info("MPV IPC connection closed")
                            break
                        continue

                    response = json.loads(response_raw)
                    
                    # Store responses for commands that expect a reply
                    if "request_id" in response and response.get("error") == "success":
                        self.globals.responses[response["request_id"]] = response
                        logger.debug(f"Stored IPC response for request {response['request_id']}")
                    
                except (json.JSONDecodeError, UnicodeDecodeError):
                    logger.debug(f"Ignoring malformed JSON from mpv: {response_raw}")
                    continue
                except ConnectionResetError:
                    logger.warning("MPV IPC connection was reset")
                    break
                except asyncio.CancelledError:
                    logger.info("IPC reader task cancelled during shutdown")
                    break
                    
        except asyncio.CancelledError:
            logger.info("IPC reader task cancelled")
            raise
        finally:
            logger.debug("IPC reader task finished")

    async def _send_command(self, command: List[str], expect_reply: bool = False) -> Optional[dict]:
        """Send a command to mpv via IPC."""
        if not self.ipc_writer or self.ipc_writer.is_closing():
            logger.error("MPV IPC connection not available")
            return None

        self.globals.request_counter += 1
        request_id = self.globals.request_counter

        cmd_payload = {"command": command, "request_id": request_id}
        message = json.dumps(cmd_payload) + "\n"

        logger.debug(f"Sending mpv command: {command} (id: {request_id})")

        try:
            self.ipc_writer.write(message.encode("utf-8"))
            await self.ipc_writer.drain()
        except (BrokenPipeError, ConnectionResetError) as e:
            logger.error(f"Failed to send command to mpv: {e}")
            return None

        if expect_reply:
            # Wait for response with timeout
            for _ in range(20):  # 2 seconds timeout
                if request_id in self.globals.responses:
                    response = self.globals.responses.pop(request_id)
                    logger.debug(f"Received reply for command {command}: {response}")
                    return response
                await asyncio.sleep(0.1)
            
            logger.warning(f"Timeout waiting for reply to command: {command}")
            return None
            
        return {"result": "success"}  # Fire-and-forget success

    # --- Playback Control Methods ---

    async def load_tracks(self, track_urls: List[str], mode: str = "replace") -> bool:
        """Load tracks into mpv playlist."""
        if not track_urls:
            logger.warning("No track URLs provided")
            return False

        for i, url in enumerate(track_urls):
            # First track uses the specified mode, subsequent tracks append
            play_mode = mode if i == 0 else "append"
            result = await self._send_command(["loadfile", url, play_mode])
            if not result:
                logger.error(f"Failed to load track: {url}")
                return False

        logger.info(f"Loaded {len(track_urls)} tracks in '{mode}' mode")
        return True

    async def pause(self) -> bool:
        """Pause playback."""
        result = await self._send_command(["set_property", "pause", True])
        return bool(result)

    async def resume(self) -> bool:
        """Resume playback."""
        result = await self._send_command(["set_property", "pause", False])
        return bool(result)

    async def stop(self, keep_playlist: bool = False) -> bool:
        """Stop playback."""
        if keep_playlist:
            result = await self._send_command(["stop", "keep-playlist"])
        else:
            result = await self._send_command(["stop"])
        return bool(result)

    async def next_track(self, force: bool = False) -> bool:
        """Play next track."""
        command = ["playlist-next", "force"] if force else ["playlist-next", "weak"]
        result = await self._send_command(command)
        return bool(result)

    async def previous_track(self, force: bool = False) -> bool:
        """Play previous track."""
        command = ["playlist-prev", "force"] if force else ["playlist-prev", "weak"]
        result = await self._send_command(command)
        return bool(result)

    async def seek(self, value: float, mode: str = "relative", is_percent: bool = False) -> bool:
        """Seek to position."""
        seek_mode = f"{mode}{'-percent' if is_percent else ''}"
        result = await self._send_command(["seek", value, seek_mode])
        return bool(result)

    async def revert_seek(self, mark: bool = False) -> bool:
        """Revert to previous seek position."""
        if mark:
            result = await self._send_command(["revert-seek", "mark"])
        else:
            result = await self._send_command(["revert-seek"])
        return bool(result)

    # --- Playlist Management Methods ---

    async def get_playlist(self) -> List[PlaylistItem]:
        """Get current playlist."""
        response = await self._send_command(["get_property", "playlist"], expect_reply=True)
        if response and response.get("data"):
            playlist_data = response["data"]
            return [PlaylistItem(**item) for item in playlist_data]
        return []

    async def clear_playlist(self) -> bool:
        """Clear the playlist."""
        result = await self._send_command(["playlist-clear"])
        return bool(result)

    async def shuffle_playlist(self) -> bool:
        """Shuffle the playlist."""
        result = await self._send_command(["playlist-shuffle"])
        return bool(result)

    async def unshuffle_playlist(self) -> bool:
        """Unshuffle the playlist."""
        result = await self._send_command(["playlist-unshuffle"])
        return bool(result)

    async def remove_from_playlist(self, index: str) -> bool:
        """Remove track from playlist by index."""
        if index.lower() != "current" and not index.isdigit():
            logger.error(f"Invalid playlist index: {index}")
            return False
        
        result = await self._send_command(["playlist-remove", index])
        return bool(result)

    async def move_in_playlist(self, from_index: int, to_index: int) -> bool:
        """Move track within playlist."""
        result = await self._send_command(["playlist-move", from_index, to_index])
        return bool(result)

    async def play_from_playlist(self, index: str) -> bool:
        """Play track from playlist by index."""
        if index.lower() not in ["current", "none"] and not index.isdigit():
            logger.error(f"Invalid playlist index: {index}")
            return False
        
        result = await self._send_command(["playlist-play-index", index])
        return bool(result)

    # --- Advanced Methods ---

    async def frame_step(self, frames: int = 1) -> bool:
        """Step forward by frames (for video)."""
        result = await self._send_command(["frame-step", frames])
        return bool(result)

    async def frame_back_step(self) -> bool:
        """Step backward by one frame (for video)."""
        result = await self._send_command(["frame-back-step"])
        return bool(result)

    # --- Lifecycle Methods ---

    async def shutdown(self) -> None:
        """Gracefully shutdown the player and cleanup resources."""
        logger.info("Initiating MPV player shutdown...")
        self.globals.shutdown_requested = True

        # 1. Send quit command to mpv
        if self.ipc_writer and not self.ipc_writer.is_closing():
            try:
                logger.info("Sending quit command to mpv...")
                self.ipc_writer.write(b'{"command": ["quit"]}\n')
                await self.ipc_writer.drain()
                logger.info("Quit command sent to mpv")
            except (BrokenPipeError, ConnectionResetError, OSError):
                logger.debug("Connection already closed when sending quit command")

        # 2. Cancel reader task
        if self.ipc_reader_task and not self.ipc_reader_task.done():
            logger.info("Cancelling IPC reader task...")
            self.ipc_reader_task.cancel()
            try:
                await asyncio.wait_for(self.ipc_reader_task, timeout=1.0)
            except (asyncio.CancelledError, asyncio.TimeoutError):
                logger.debug("IPC reader task cancelled/timed out")

        # 3. Wait for mpv process to exit gracefully
        if self.process and self.process.returncode is None:
            try:
                logger.info("Waiting for mpv process to exit...")
                await asyncio.wait_for(self.process.wait(), timeout=2.0)
                logger.info("mpv process exited gracefully")
            except asyncio.TimeoutError:
                logger.warning("mpv process didn't exit gracefully, terminating...")
                self.process.terminate()
                try:
                    await asyncio.wait_for(self.process.wait(), timeout=1.0)
                except asyncio.TimeoutError:
                    logger.warning("Force killing mpv process...")
                    self.process.kill()
                    await self.process.wait()

        # 4. Close IPC streams
        if self.ipc_writer:
            logger.info("Closing IPC writer...")
            self.ipc_writer.close()
            if hasattr(self.ipc_writer, 'wait_closed'):
                try:
                    await asyncio.wait_for(self.ipc_writer.wait_closed(), timeout=1.0)
                except asyncio.TimeoutError:
                    logger.warning("IPC writer close timed out")

        # 5. Clean up socket file
        if self.socket_path and os.path.exists(self.socket_path):
            try:
                os.remove(self.socket_path)
                logger.info("IPC socket file cleaned up")
            except OSError as e:
                logger.error(f"Error removing socket file: {e}")

        logger.info("MPV player shutdown completed")

    # --- Status Methods ---

    @property
    def is_running(self) -> bool:
        """Check if the player is running."""
        return (
            self.process is not None 
            and self.process.returncode is None
            and self.ipc_writer is not None
            and not self.ipc_writer.is_closing()
        )

    def get_proxy_url(self, track_id: str) -> str:
        """Generate proxy URL for a track."""
        return f"http://127.0.0.1:{self.port}/proxy_audio?track_id={track_id}"


# --- Player Factory ---

_player_instance: Optional[MpvPlayer] = None


async def get_player(port: int = 8000) -> MpvPlayer:
    """Get or create the global player instance."""
    global _player_instance
    
    if _player_instance is None or not _player_instance.is_running:
        if _player_instance is not None:
            await _player_instance.shutdown()
        
        _player_instance = MpvPlayer(port=port)
        await _player_instance.start()
    
    return _player_instance


async def shutdown_player() -> None:
    """Shutdown the global player instance."""
    global _player_instance
    
    if _player_instance is not None:
        await _player_instance.shutdown()
        _player_instance = None