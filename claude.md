# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

`mcp-dabmusic` is a Python MCP service that bridges music search and playback from a DAB-like API with local `mpv` media player control. The service acts as a proxy to handle CDN URL expirations and provides comprehensive music playback controls through MCP tools.


![](assets/2025-08-14-16-59-56.png)

## Development Commands

### Installation and Setup
```bash
# Install in development mode
pip install -e .

# Install using uv (preferred)
uv install
```

### Running the Service
```bash
# Run with default port (8000)
mcp-dabmusic

# Run with custom port
mcp-dabmusic --port 8080
```

### Testing
```bash
# Test API client functionality
python test_api_client.py

# Test MCP CLI with environment query
env query="lana del ray" uv run test_mcp_cli.py
```

## Architecture Overview

The service operates as a FastMCP-based HTTP server with these key architectural components:

### Core Components
1. **MCP Server (`main.py`)**: FastMCP application exposing music control tools
2. **DAB API Client (`dab_api.py`)**: HTTP client for music search and stream URL retrieval  
3. **MPV IPC Integration**: Unix socket-based communication with mpv subprocess
4. **Audio Proxy**: Local HTTP endpoint that fetches fresh CDN URLs and streams audio

### Key Architectural Patterns
- **Lifespan Management**: `AppContext` manages mpv subprocess lifecycle and IPC connections
- **Proxy Pattern**: Local proxy URLs prevent CDN URL expiration issues  
- **Async IPC**: Background task continuously reads mpv responses and routes them by request_id
- **Error Handling Decorator**: `@with_error_handling` provides consistent error responses across tools

### MPV Integration Flow
1. Tool functions generate proxy URLs (`http://127.0.0.1:PORT/proxy_audio?track_id=ID`)
2. Commands sent to mpv via JSON IPC (`send_mpv_command`)
3. MPV requests audio from proxy endpoint
4. Proxy fetches fresh stream URL from DAB API and redirects (HTTP 302)
5. Background IPC reader task processes mpv responses

## Critical Implementation Details

### IPC Communication
- Uses Unix domain socket with JSON messages
- Request/response correlation via `request_id` counter
- Background task (`ipc_reader_task`) continuously reads mpv output
- Responses stored in `ipc_globals["responses"]` dict for retrieval

### Error Handling
The `@with_error_handling` decorator wraps tool functions to:
- Catch exceptions and return `OperationResult.error()`
- Preserve function signatures for MCP tool registration
- Uses `functools.wraps` and explicit `__name__`/`__qualname__` assignment

### Search Strategy
`get_search_strategy()` determines search order based on query keywords:
- Album keywords → search albums first
- Artist keywords → search artists first
- Default → search tracks first

### Track Playback Modes
`_play_track_ids()` supports two modes:
- `replace`: Clear playlist and play new tracks
- `append`: Add tracks to existing playlist

## Data Models

### Core Models (dab_api.py)
- `Track`: Individual song with metadata
- `Album`: Album with track list
- `Artist`: Artist information
- All models include `type` literal for union discrimination

### MCP Response Models (main.py)
- `SearchResultItem`: Standardized search results
- `PlaylistItem`: MPV playlist entry representation
- `OperationResult`: Consistent success/error responses with status and data

## Environment Configuration

### Logging
- `LOG_LEVEL`: Set logging verbosity (default: "INFO")
- `LOG_FILE`: Log file path (default: "mcp_dabmusic.log")

### Dependencies
- Python 3.10+ required
- Core: `mcp>=1.9.0`, `httpx`, `fastapi`, `pydantic`
- External: `mpv` binary must be installed and in PATH (the service exclusively uses mpv for media playback)

## Tool Categories

### Search Tools
- `search()`: Direct API search with type specification
- `play_with_query()`: Intelligent search with automatic type detection

### Playback Control
- `play_song()`, `play_album()`: Direct ID-based playback
- `pause()`, `resume()`, `stop()`: Basic transport controls
- `seek()`, `revert_seek()`: Position control

### Playlist Management
- `get_playlist()`, `clear_playlist()`: Playlist state
- `next_track()`, `previous_track()`: Navigation
- `shuffle_playlist()`, `unshuffle_playlist()`: Ordering
- `remove_from_playlist()`, `move_in_playlist()`, `play_from_playlist()`: Manipulation

## Testing Approach

### Test Files
- `test_api_client.py`: DAB API client functionality
- `test_mcp_cli.py`: MCP tool integration testing

### Manual Testing
Use environment variables to test specific queries:
```bash
env query="artist name" uv run test_mcp_cli.py
```
