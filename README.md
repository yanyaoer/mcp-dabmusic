# MCP Dab Music Player

An MCP service for searching and playing music from a DAB-like API, inspired by the functionality of `dabcli`.

This service exposes tools to search for artists, albums, and songs, and can play them using a local media player.

## Installation

1.  Ensure you have Python 3.9+ and `pip` installed.
2.  Clone this repository.
3.  Install the project dependencies from the root directory of the project:

    ```bash
    pip install -e .
    ```

## Usage

To run the MCP service, execute the following command in your terminal:

```bash
mcp-dabmusic --player <player_name>
```

Replace `<player_name>` with your preferred media player. Supported options are:
- `mpv` (default)
- `vlc`
- `mpg123`

Example:
```bash
mcp-dabmusic --player vlc
```

Make sure the selected player is installed on your system and accessible in your system's PATH.

## Exposed MCP Tools

- **`search(query: str, type: str)`**: Search for music.
  - `type` can be `track`, `album`, or `artist`.
- **`play_song(track_id: str)`**: Play a single song by its ID.
- **`play_album(album_id: str)`**: Play an entire album by its ID.


```bash
env query="lana del ray" uv run test_mcp_cli.py
```

reference:
- https://github.com/bradfitz/mcp
- https://mpv.io/manual/master/#playlist-manipulation
