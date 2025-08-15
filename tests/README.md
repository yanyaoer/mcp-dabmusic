# MCP-DabMusic Test Suite

This directory contains the comprehensive test suite for the mcp-dabmusic service.

## 📁 File Organization

### 🧪 Comprehensive Test Suite
- **`test_api_client_comprehensive.py`** - Full DAB API client testing
- **`test_mcp_tools_comprehensive.py`** - All MCP tools integration tests
- **`test_error_handling.py`** - Error scenarios and edge cases
- **`test_playlist_management.py`** - Playlist operations testing

### 📜 Legacy Tests (Moved from Root)
- **`test_api_client_legacy.py`** - Basic API client test
- **`test_mcp_cli_legacy.py`** - Basic MCP CLI test

### 🔧 Test Infrastructure
- **`conftest.py`** - Pytest configuration and fixtures
- **`run_all_tests.py`** - Comprehensive test runner
- **`__init__.py`** - Test package marker

## 🚀 Quick Start

```bash
# Run all tests
python tests/run_all_tests.py

# Run with pytest
pytest

# Run legacy tests
python tests/test_api_client_legacy.py
env query="coldplay" python tests/test_mcp_cli_legacy.py
```

For detailed testing instructions, see [../TESTING.md](../TESTING.md).

## ✅ Test Coverage

- **20+ MCP Tools** - All service endpoints tested
- **Error Handling** - Network, API, and IPC errors
- **Edge Cases** - Unicode, large playlists, concurrent operations
- **Integration** - Full service workflow testing
- **Unit Tests** - Individual component testing

The test suite ensures the mcp-dabmusic service is robust and reliable across all use cases.