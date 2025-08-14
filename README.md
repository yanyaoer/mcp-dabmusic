# MCP Dab Music Player

An MCP service for searching and playing music from a DAB-like API, inspired by the functionality of `dabcli`.

This service exposes tools to search for artists, albums, and songs, and can play them using a local media player.

![](./assets/2025-08-14-16-59-56.png)

## Installation

1.  Ensure you have Python 3.10+ and `pip` installed.
2.  Clone this repository.
3.  Install the project dependencies from the root directory of the project:

    ```bash
    pip install -e .
    ```

## Usage

To run the MCP service, execute the following command in your terminal:

```bash
mcp-dabmusic
```

The service uses `mpv` as the media player and will start on the default port (8000). You can specify a custom port:

```bash
mcp-dabmusic --port 8080
```

Make sure `mpv` is installed on your system and accessible in your system's PATH.

## Exposed MCP Tools

- **`search(query: str, type: str)`**: Search for music.
  - `type` can be `track`, `album`, or `artist`.
- **`play_song(track_id: str, add_to_queue: bool = False)`**: Play a single song by its ID. If `add_to_queue` is `True`, it's added to the playlist.
- **`play_album(album_id: str, add_to_queue: bool = False)`**: Play an entire album by its ID. If `add_to_queue` is `True`, it's added to the playlist.
- **`play_with_query(query: str, add_to_queue: bool = False)`**: Intelligently search and play music based on a query. If `add_to_queue` is `True`, it's added to the playlist.
- **Playback controls**: `pause()`, `resume()`, `stop()`, `seek()`, etc.
- **Playlist management**: `get_playlist()`, `next_track()`, `previous_track()`, `shuffle_playlist()`, etc.


```bash
env query="lana del ray" uv run test_mcp_cli.py
```

reference:
- https://github.com/bradfitz/mcp
- https://mpv.io/manual/master/#playlist-manipulation
