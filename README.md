# MCP Dab Music Player

An MCP service for searching and playing music from a DAB-like API, inspired by the functionality of `dabcli`.

This service exposes tools to search for artists, albums, and songs, and can play them using a local media player.

![](./assets/2025-08-14-16-59-56.png)

## Installation

1.  Ensure you have Python 3.10+ and `pip` installed.
2.  Clone this repository.
3.  Install the project dependencies from the root directory of the project:

    ```bash
    # Basic installation
    pip install -e .
    
    # Install with test dependencies
    pip install -e .[test]
    
    # Using uv (recommended)
    uv install
    
    # Using uv with test dependencies
    uv install --extra test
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

## Testing

The project includes a comprehensive test suite covering all functionality:

### Running Tests

```bash
# Run all tests (recommended)
python tests/run_all_tests.py

# Run with pytest
pytest

# Run specific test categories
pytest -m unit          # Unit tests only
pytest -m integration   # Integration tests only

# Manual testing with environment query
env query="lana del ray" python tests/test_mcp_cli_legacy.py
```

### Test Structure

- **Unit Tests**: API client, error handling, core logic
- **Integration Tests**: MCP tools, playlist management  
- **Test Configuration**: Centralized in `pyproject.toml`
- **Coverage**: 20+ MCP tools, all error scenarios, edge cases

For detailed testing information, see [TESTING.md](TESTING.md).

## References
- https://github.com/bradfitz/mcp
- https://mpv.io/manual/master/#playlist-manipulation
