"""
Pytest configuration and fixtures for mcp-dabmusic tests.
"""
import pytest
import asyncio
import os
import tempfile
from unittest.mock import AsyncMock, MagicMock

from mcp_dabmusic.dab_api import DabApiClient
from mcp_dabmusic.main import AppContext


@pytest.fixture(scope="session")
def event_loop():
    """Create an instance of the default event loop for the test session."""
    loop = asyncio.get_event_loop_policy().new_event_loop()
    yield loop
    loop.close()


@pytest.fixture
def mock_dab_client():
    """Create a mock DAB API client."""
    client = AsyncMock(spec=DabApiClient)
    
    # Default successful responses
    client.search.return_value = MagicMock()
    client.search.return_value.results = []
    
    client.get_album.return_value = None
    client.get_stream_url.return_value = "https://example.com/stream.mp3"
    
    return client


@pytest.fixture  
def mock_app_context(mock_dab_client):
    """Create a mock AppContext for testing."""
    context = AppContext(api_client=mock_dab_client, port=8000)
    
    # Mock IPC components
    context.ipc_writer = AsyncMock()
    context.ipc_writer.is_closing.return_value = False
    context.ipc_reader = AsyncMock()
    context.ipc_reader_task = AsyncMock()
    context.ipc_globals = {
        "request_counter": 0,
        "responses": {}
    }
    
    return context


@pytest.fixture
def mock_mcp_context(mock_app_context):
    """Create a mock MCP context for testing tools."""
    mock_ctx = MagicMock()
    mock_ctx.request_context.lifespan_context = mock_app_context
    mock_ctx.info = AsyncMock()
    mock_ctx.error = AsyncMock()
    return mock_ctx


@pytest.fixture
def temp_socket_path():
    """Create a temporary socket path for testing."""
    with tempfile.NamedTemporaryFile(delete=False) as f:
        socket_path = f.name
    
    yield socket_path
    
    # Cleanup
    try:
        os.unlink(socket_path)
    except OSError:
        pass


@pytest.fixture
def mock_mpv_process():
    """Create a mock MPV process for testing."""
    process = AsyncMock()
    process.returncode = None
    process.pid = 12345
    process.wait.return_value = 0
    process.kill = MagicMock()
    return process


@pytest.fixture
def sample_track_data():
    """Sample track data for testing."""
    return {
        "id": "track_123",
        "type": "track", 
        "title": "Yellow",
        "artist": "Coldplay",
        "artistId": "artist_456",
        "albumTitle": "Parachutes",
        "albumId": "album_789",
        "duration": 266
    }


@pytest.fixture
def sample_album_data():
    """Sample album data for testing."""
    return {
        "id": "album_789",
        "type": "album",
        "title": "Parachutes",
        "artist": "Coldplay", 
        "cover": "https://example.com/cover.jpg",
        "trackCount": 10,
        "tracks": [
            {
                "id": "track_123",
                "type": "track",
                "title": "Yellow", 
                "artist": "Coldplay",
                "albumTitle": "Parachutes",
                "duration": 266
            },
            {
                "id": "track_124", 
                "type": "track",
                "title": "Trouble",
                "artist": "Coldplay",
                "albumTitle": "Parachutes", 
                "duration": 272
            }
        ]
    }


@pytest.fixture
def sample_artist_data():
    """Sample artist data for testing."""
    return {
        "id": "artist_456",
        "type": "artist",
        "name": "Coldplay",
        "image": "https://example.com/artist.jpg"
    }


@pytest.fixture
def sample_search_response(sample_track_data):
    """Sample search response data for testing."""
    return {
        "results": [sample_track_data]
    }


# Test environment configuration
@pytest.fixture(autouse=True)
def test_environment():
    """Set up test environment variables."""
    original_env = os.environ.copy()
    
    # Set test-specific environment variables
    os.environ["LOG_LEVEL"] = "DEBUG"
    os.environ["LOG_FILE"] = "/tmp/mcp_dabmusic_test.log"
    
    yield
    
    # Restore original environment
    os.environ.clear()
    os.environ.update(original_env)


# Markers for different test categories
def pytest_configure(config):
    """Configure pytest markers."""
    config.addinivalue_line(
        "markers", "unit: Unit tests that don't require external dependencies"
    )
    config.addinivalue_line(
        "markers", "integration: Integration tests that require the full service"
    )
    config.addinivalue_line(
        "markers", "slow: Tests that may take longer to run"
    )
    config.addinivalue_line(
        "markers", "network: Tests that require network access"
    )


# Async test helper
@pytest.fixture
def run_async():
    """Helper to run async functions in tests."""
    def _run_async(coro):
        loop = asyncio.get_event_loop()
        return loop.run_until_complete(coro)
    return _run_async