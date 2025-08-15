# Testing Guide for MCP-DabMusic

This document describes the comprehensive testing suite for the mcp-dabmusic service.

## Test Structure

The test suite is organized into several categories:

### 🧪 Unit Tests
- **API Client Tests** (`test_api_client_comprehensive.py`): Tests DAB API client functionality
- **Error Handling Tests** (`test_error_handling.py`): Tests error scenarios and edge cases

### 🔗 Integration Tests  
- **MCP Tools Tests** (`test_mcp_tools_comprehensive.py`): Tests all MCP tool endpoints
- **Playlist Management Tests** (`test_playlist_management.py`): Tests playlist operations

### 📁 Test Files

```
tests/
├── __init__.py                           # Test package
├── conftest.py                          # Pytest configuration and fixtures
├── test_api_client_comprehensive.py     # DAB API client unit tests
├── test_mcp_tools_comprehensive.py      # MCP tools integration tests  
├── test_error_handling.py               # Error handling and edge cases
├── test_playlist_management.py          # Playlist management tests
├── test_api_client_legacy.py            # Legacy API client test (moved from root)
├── test_mcp_cli_legacy.py              # Legacy MCP CLI test (moved from root)
└── run_all_tests.py                     # Comprehensive test runner
```

## Running Tests

### Prerequisites

1. Install dependencies:
```bash
pip install -e .
# or
uv install
```

2. Install test dependencies:
```bash
pip install pytest pytest-asyncio
```

3. Ensure `mpv` is installed and available in PATH

### Running All Tests

#### Option 1: Comprehensive Test Runner (Recommended)
```bash
python tests/run_all_tests.py
```

This runs all test suites and provides detailed reporting including:
- Unit tests
- Integration tests  
- Pytest suite
- Service availability checks
- Comprehensive summary

#### Option 2: Pytest
```bash
pytest tests/ -v
```

#### Option 3: Individual Test Modules

Run specific test categories:

```bash
# API client tests
python tests/test_api_client_comprehensive.py

# MCP tools integration tests  
python tests/test_mcp_tools_comprehensive.py

# Error handling tests
python tests/test_error_handling.py

# Playlist management tests
python tests/test_playlist_management.py
```

### Running Legacy Tests

The original test files have been moved to tests directory:

```bash
# Legacy API client test
python tests/test_api_client_legacy.py

# Legacy MCP CLI test
env query="coldplay yellow" python tests/test_mcp_cli_legacy.py
```

## Test Categories

### 🔍 What Each Test Suite Covers

#### API Client Tests (`test_api_client_comprehensive.py`)
- ✅ Track, album, and artist search
- ✅ Album details retrieval
- ✅ Stream URL fetching
- ✅ Network error handling
- ✅ HTTP error responses
- ✅ Invalid JSON handling
- ✅ Empty results handling
- ✅ Concurrent request handling

#### MCP Tools Integration Tests (`test_mcp_tools_comprehensive.py`)
- ✅ All 20+ MCP tool endpoints
- ✅ Search functionality (tracks, albums, artists)
- ✅ Playback controls (play, pause, resume, stop)
- ✅ Playlist management (navigation, shuffling, manipulation)
- ✅ Seek operations and frame stepping
- ✅ Intelligent play with query
- ✅ Error handling for invalid parameters
- ✅ Tool parameter validation

#### Error Handling Tests (`test_error_handling.py`) 
- ✅ Network connectivity issues
- ✅ API timeout handling
- ✅ Malformed responses
- ✅ MPV IPC connection errors
- ✅ Decorator functionality preservation
- ✅ Unicode and special character handling
- ✅ Concurrent operation resilience
- ✅ Resource cleanup on failures

#### Playlist Management Tests (`test_playlist_management.py`)
- ✅ Track loading in replace/append modes
- ✅ Playlist creation workflows
- ✅ Navigation (next/previous tracks)
- ✅ Shuffling and unshuffling
- ✅ Item manipulation (move, remove, play from index)
- ✅ State management and persistence
- ✅ Large playlist performance
- ✅ Concurrent modification handling
- ✅ Index validation and boundary conditions

## Test Configuration

### Pytest Configuration (`pytest.ini`)
- Configured for async testing
- Proper test discovery patterns
- Warning filters
- Custom markers for test categorization

### Test Fixtures (`conftest.py`)
- Mock DAB API client
- Mock MCP context
- Mock MPV process
- Sample test data (tracks, albums, artists)
- Test environment setup

## Test Markers

Tests are categorized with markers:

```bash
# Run only unit tests
pytest -m unit

# Run only integration tests  
pytest -m integration

# Run only slow tests
pytest -m slow

# Run only network-dependent tests
pytest -m network
```

## Continuous Integration

For CI/CD pipelines, use:

```bash
# Fast test run (unit tests only)
pytest tests/ -m "unit" --tb=short

# Full test run  
python tests/run_all_tests.py

# With coverage
pytest tests/ --cov=mcp_dabmusic --cov-report=html
```

## Expected Test Behavior

### ✅ What Should Pass
- All unit tests should pass without external dependencies
- API client tests should handle mock responses correctly
- Error handling should gracefully manage all failure scenarios
- MCP tool parameter validation should work correctly

### ⚠️ What May Fail in Real Environment
- Integration tests requiring actual DAB API access
- MPV-dependent functionality without mpv installed
- Network-dependent tests in offline environments

### 🔧 Troubleshooting

#### Common Issues:

1. **MPV not found**: Install mpv binary
2. **Network errors**: Check internet connectivity for API tests
3. **Permission errors**: Ensure write access for log files
4. **Port conflicts**: Tests use ports 8000, 8001, 8999

#### Debug Mode:
```bash
LOG_LEVEL=DEBUG python tests/run_all_tests.py
```

## Test Coverage

The test suite aims for:
- 🎯 **90%+ code coverage** for core functionality
- 🛡️ **100% error path coverage** for critical operations  
- 🔄 **Full API surface coverage** for all MCP tools
- 🧪 **Edge case coverage** for boundary conditions

## Contributing New Tests

When adding new functionality:

1. Add unit tests for the core logic
2. Add integration tests for MCP tool endpoints
3. Add error handling tests for failure scenarios
4. Update test documentation
5. Ensure all tests pass before submitting

For more details on the service architecture and functionality, see [CLAUDE.md](CLAUDE.md).