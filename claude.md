# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

`mcp-dabmusic` is a Python MCP service that bridges music search and playback from a DAB-like API with local `mpv` media player control. The service acts as a proxy to handle CDN URL expirations and provides comprehensive music playback controls through MCP tools.


![](assets/2025-08-14-16-59-56.png)

## Development Commands
use `uv` for develop management, such as package install, testing, code formatting

### Installation and Setup
```bash
# Install in development mode
pip install -e .

# Install with test dependencies
pip install -e .[test]

# Install using uv (preferred)
uv install

# Install with test dependencies using uv
uv install --extra test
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
3. **Player Module (`player.py`)**: Encapsulated MPV player management with IPC communication
4. **Audio Proxy**: Local HTTP endpoint that fetches fresh CDN URLs and streams audio

### Key Architectural Patterns
- **Player Abstraction**: `MpvPlayer` class encapsulates all mpv IPC logic
- **Factory Pattern**: `get_player()` provides singleton player instance management
- **Proxy Pattern**: Local proxy URLs prevent CDN URL expiration issues  
- **Async IPC**: Background task continuously reads mpv responses and routes them by request_id
- **Error Handling Decorator**: `@with_error_handling` provides consistent error responses across tools

### MPV Integration Flow
1. Tool functions call player methods (e.g., `player.load_tracks()`)
2. Player generates proxy URLs and sends commands to mpv via JSON IPC
3. MPV requests audio from proxy endpoint
4. Proxy fetches fresh stream URL from DAB API and redirects (HTTP 302)
5. Background IPC reader task processes mpv responses

### Player Module (`player.py`)
The player module provides a clean interface for mpv control:

#### MpvPlayer Class
- **Lifecycle**: `start()`, `shutdown()`, `is_running`
- **Playback**: `load_tracks()`, `pause()`, `resume()`, `stop()`
- **Navigation**: `next_track()`, `previous_track()`, `seek()`
- **Playlist**: `get_playlist()`, `clear_playlist()`, `shuffle_playlist()`
- **Advanced**: `frame_step()`, `revert_seek()`

#### Factory Functions
- `get_player(port)`: Get or create singleton player instance
- `shutdown_player()`: Shutdown global player instance

#### Benefits of Player Module
- **Separation of Concerns**: IPC logic isolated from MCP tools
- **Testability**: Player can be tested independently
- **Reusability**: Player class can be used outside MCP context
- **Maintainability**: Single place for all mpv interaction logic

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

### Comprehensive Test Suite
The project includes a full test suite with multiple categories:

#### Test Structure
```
tests/
├── test_api_client_comprehensive.py     # DAB API client unit tests
├── test_mcp_tools_comprehensive.py      # MCP tools integration tests
├── test_error_handling.py               # Error handling and edge cases
├── test_playlist_management.py          # Playlist management tests
├── test_api_client_legacy.py            # Legacy API client test (moved from root)
├── test_mcp_cli_legacy.py              # Legacy MCP CLI test (moved from root)
├── conftest.py                          # Pytest configuration and fixtures
└── run_all_tests.py                     # Comprehensive test runner
```

#### Running Tests
```bash
# Run all tests (recommended)
python tests/run_all_tests.py

# Run with pytest
pytest

# Run specific test categories
pytest -m unit          # Unit tests only
pytest -m integration   # Integration tests only

# Run individual test files
python tests/test_api_client_comprehensive.py

# Run legacy tests
python tests/test_api_client_legacy.py
python tests/test_mcp_cli_legacy.py
```

#### Test Configuration
- All test configuration is in `pyproject.toml` under `[tool.pytest.ini_options]`
- Test dependencies defined in `[project.optional-dependencies.test]`
- Supports async testing with proper fixtures and mocking

#### Legacy Test Files
- `tests/test_api_client_legacy.py`: Basic DAB API client functionality (moved from root)
- `tests/test_mcp_cli_legacy.py`: Basic MCP tool integration testing (moved from root)

#### Manual Testing
Use environment variables to test specific queries:
```bash
env query="artist name" python tests/test_mcp_cli_legacy.py
```
