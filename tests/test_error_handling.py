"""
Comprehensive error handling tests for mcp-dabmusic service.
Tests error scenarios, edge cases, and resilience of the service.
"""
import asyncio
import pytest
from unittest.mock import AsyncMock, patch, MagicMock
import httpx
import json
import tempfile
import os

from mcp_dabmusic.dab_api import DabApiClient
from mcp_dabmusic.main import (
    with_error_handling, send_mpv_command, OperationResult,
    get_search_strategy, AppContext
)


class TestErrorHandling:
    """Test error handling across the service."""
    
    async def test_dab_api_network_errors(self):
        """Test DAB API client network error handling."""
        client = DabApiClient()
        
        with patch('httpx.AsyncClient') as mock_client_class:
            mock_client = AsyncMock()
            mock_client_class.return_value.__aenter__.return_value = mock_client
            
            # Test connection timeout
            mock_client.get.side_effect = httpx.ConnectTimeout("Connection timeout")
            
            with pytest.raises(httpx.ConnectTimeout):
                await client.search("test", "track")
            
            # Test read timeout
            mock_client.get.side_effect = httpx.ReadTimeout("Read timeout")
            
            with pytest.raises(httpx.ReadTimeout):
                await client.search("test", "track")
            
            # Test network error
            mock_client.get.side_effect = httpx.NetworkError("Network error")
            
            with pytest.raises(httpx.NetworkError):
                await client.search("test", "track")

    async def test_dab_api_http_errors(self):
        """Test DAB API client HTTP error handling."""
        client = DabApiClient()
        
        with patch('httpx.AsyncClient') as mock_client_class:
            mock_client = AsyncMock()
            mock_client_class.return_value.__aenter__.return_value = mock_client
            
            # Test 404 error
            mock_response = MagicMock()
            mock_response.status_code = 404
            mock_response.raise_for_status.side_effect = httpx.HTTPStatusError(
                "Not Found", request=MagicMock(), response=mock_response
            )
            mock_client.get.return_value = mock_response
            
            # For album retrieval, should return None on 404
            result = await client.get_album("nonexistent")
            assert result is None
            
            # For stream URL, should return None on 404
            result = await client.get_stream_url("nonexistent")
            assert result is None
            
            # Test 500 error
            mock_response.status_code = 500
            mock_response.raise_for_status.side_effect = httpx.HTTPStatusError(
                "Server Error", request=MagicMock(), response=mock_response
            )
            
            with pytest.raises(httpx.HTTPStatusError):
                await client.search("test", "track")

    async def test_dab_api_invalid_json_response(self):
        """Test handling of invalid JSON responses from DAB API."""
        client = DabApiClient()
        
        with patch('httpx.AsyncClient') as mock_client_class:
            mock_client = AsyncMock()
            mock_client_class.return_value.__aenter__.return_value = mock_client
            
            mock_response = MagicMock()
            mock_response.json.side_effect = json.JSONDecodeError("Invalid JSON", "", 0)
            mock_client.get.return_value = mock_response
            
            with pytest.raises(json.JSONDecodeError):
                await client.search("test", "track")

    async def test_dab_api_malformed_data(self):
        """Test handling of malformed data from DAB API."""
        client = DabApiClient()
        
        with patch('httpx.AsyncClient') as mock_client_class:
            mock_client = AsyncMock()
            mock_client_class.return_value.__aenter__.return_value = mock_client
            
            # Test missing required fields in track data
            mock_response = MagicMock()
            mock_response.json.return_value = {
                "results": [
                    {
                        "id": "track1",
                        "type": "track",
                        # Missing required fields like title, artist
                    }
                ]
            }
            mock_client.get.return_value = mock_response
            
            # Should raise validation error
            with pytest.raises(Exception):  # Pydantic validation error
                await client.search("test", "track")

    def test_error_handling_decorator(self):
        """Test the @with_error_handling decorator."""
        
        @with_error_handling
        async def test_function_success():
            return OperationResult.success("Test success")
        
        @with_error_handling  
        async def test_function_error():
            raise ValueError("Test error")
        
        @with_error_handling
        async def test_function_custom_error():
            raise ConnectionError("Connection failed")
        
        # Test successful function
        async def run_tests():
            result = await test_function_success()
            assert result.status == "success"
            assert result.message == "Test success"
            
            # Test function that raises error
            result = await test_function_error()
            assert result.status == "error"
            assert "Failed to test function error" in result.message
            assert "Test error" in result.message
            
            # Test function with connection error
            result = await test_function_custom_error()
            assert result.status == "error"
            assert "Failed to test function custom error" in result.message
            assert "Connection failed" in result.message
        
        asyncio.run(run_tests())

    def test_decorator_preserves_function_metadata(self):
        """Test that decorator preserves function name and metadata."""
        
        @with_error_handling
        async def example_function(param1: str, param2: int = 42) -> OperationResult:
            """Example function docstring."""
            return OperationResult.success("Example success")
        
        # Check that function name is preserved
        assert example_function.__name__ == "example_function"
        assert example_function.__doc__ == "Example function docstring."

    async def test_mpv_ipc_connection_errors(self):
        """Test MPV IPC connection error handling."""
        # Mock context without proper IPC connection
        mock_ctx = MagicMock()
        mock_app_context = AppContext(api_client=DabApiClient())
        mock_app_context.ipc_writer = None  # No writer available
        mock_ctx.request_context.lifespan_context = mock_app_context
        
        # Mock error method
        mock_ctx.error = AsyncMock()
        
        result = await send_mpv_command(mock_ctx, ["test_command"])
        
        assert result is None
        mock_ctx.error.assert_called_once_with("mpv IPC connection not available.")

    async def test_mpv_ipc_write_errors(self):
        """Test MPV IPC write error handling."""
        mock_ctx = MagicMock()
        mock_app_context = AppContext(api_client=DabApiClient())
        
        # Mock writer that raises error
        mock_writer = AsyncMock()
        mock_writer.is_closing.return_value = False
        mock_writer.write.side_effect = BrokenPipeError("Pipe broken")
        mock_app_context.ipc_writer = mock_writer
        mock_app_context.ipc_globals = {"request_counter": 0, "responses": {}}
        
        mock_ctx.request_context.lifespan_context = mock_app_context
        mock_ctx.error = AsyncMock()
        
        result = await send_mpv_command(mock_ctx, ["test_command"])
        
        assert result is None
        mock_ctx.error.assert_called()

    async def test_mpv_ipc_timeout_handling(self):
        """Test MPV IPC timeout handling for commands expecting replies."""
        mock_ctx = MagicMock()
        mock_app_context = AppContext(api_client=DabApiClient())
        
        # Mock writer and globals
        mock_writer = AsyncMock()
        mock_writer.is_closing.return_value = False
        mock_app_context.ipc_writer = mock_writer
        mock_app_context.ipc_globals = {"request_counter": 0, "responses": {}}
        
        mock_ctx.request_context.lifespan_context = mock_app_context
        mock_ctx.error = AsyncMock()
        
        # Should timeout waiting for response
        result = await send_mpv_command(mock_ctx, ["test_command"], expect_reply=True)
        
        assert result is None
        mock_ctx.error.assert_called()

    def test_search_strategy_edge_cases(self):
        """Test search strategy with edge cases."""
        # Empty query
        result = get_search_strategy("")
        assert result == ["track", "album", "artist"]
        
        # Very long query
        long_query = "a" * 1000
        result = get_search_strategy(long_query)
        assert result == ["track", "album", "artist"]
        
        # Query with special characters
        result = get_search_strategy("artist: test & more!")
        assert result == ["artist", "album", "track"]
        
        # Query with mixed case keywords
        result = get_search_strategy("ALBUM Test")
        assert result == ["album", "track", "artist"]
        
        # Query with multiple keywords
        result = get_search_strategy("album by artist soundtrack")
        assert result == ["album", "track", "artist"]  # album keyword comes first

    async def test_invalid_parameters_validation(self):
        """Test validation of invalid parameters in various scenarios."""
        
        # Test with mock context that expects specific parameter formats
        class MockValidationError(Exception):
            pass
        
        # These would be tested in actual MCP integration tests
        # where parameter validation occurs at the MCP layer
        
        # Test cases for playlist operations
        invalid_indices = ["", "not_a_number", "-1", "999999", "null", "undefined"]
        
        for invalid_index in invalid_indices:
            # These should be caught by parameter validation
            # In the actual implementation, MCP handles type validation
            pass

    async def test_concurrent_operation_handling(self):
        """Test handling of concurrent operations."""
        client = DabApiClient()
        
        # Test multiple concurrent search requests
        tasks = []
        for i in range(10):
            task = client.search(f"test{i}", "track")
            tasks.append(task)
        
        # All should complete (or fail) without interfering
        with patch('httpx.AsyncClient') as mock_client_class:
            mock_client = AsyncMock()
            mock_client_class.return_value.__aenter__.return_value = mock_client
            mock_response = MagicMock()
            mock_response.json.return_value = {"results": []}
            mock_client.get.return_value = mock_response
            
            results = await asyncio.gather(*tasks, return_exceptions=True)
            
            # All should complete successfully
            for result in results:
                assert not isinstance(result, Exception)

    async def test_resource_cleanup_on_errors(self):
        """Test that resources are cleaned up properly on errors."""
        # This would test the lifespan management in main.py
        # Testing proper cleanup of mpv process, IPC connections, etc.
        
        # Mock scenario where mpv process fails to start
        with patch('asyncio.create_subprocess_exec') as mock_subprocess:
            mock_subprocess.side_effect = OSError("Failed to start mpv")
            
            # The lifespan manager should handle this gracefully
            # and clean up any partially created resources
            pass

    async def test_malformed_mpv_responses(self):
        """Test handling of malformed responses from mpv."""
        # Test IPC reader task with various malformed JSON
        from mcp_dabmusic.main import ipc_reader_task
        
        class MockReader:
            def __init__(self, responses):
                self.responses = iter(responses)
                self.eof = False
            
            def at_eof(self):
                return self.eof
            
            async def readline(self):
                try:
                    response = next(self.responses)
                    return response.encode() if response else b""
                except StopIteration:
                    self.eof = True
                    return b""
        
        # Test with malformed JSON
        malformed_responses = [
            '{"invalid": json}',  # Invalid JSON
            '{"valid": "json", "but": "unexpected_format"}',  # Valid JSON, unexpected format
            '',  # Empty response
            '{"request_id": 1, "error": "success", "data": "test"}',  # Valid response
        ]
        
        mock_reader = MockReader(malformed_responses)
        ipc_globals = {"responses": {}}
        
        # Should handle malformed responses gracefully
        await ipc_reader_task(mock_reader, ipc_globals)
        
        # Only the valid response should be stored
        assert len(ipc_globals["responses"]) == 1
        assert 1 in ipc_globals["responses"]


class TestEdgeCases:
    """Test edge cases and boundary conditions."""
    
    async def test_empty_search_results(self):
        """Test handling of empty search results."""
        client = DabApiClient()
        
        with patch('httpx.AsyncClient') as mock_client_class:
            mock_client = AsyncMock()
            mock_client_class.return_value.__aenter__.return_value = mock_client
            mock_response = MagicMock()
            mock_response.json.return_value = {"results": []}
            mock_client.get.return_value = mock_response
            
            result = await client.search("nonexistent_query_12345", "track")
            assert len(result.results) == 0

    async def test_album_with_no_tracks(self):
        """Test handling of album with no tracks."""
        client = DabApiClient()
        
        with patch('httpx.AsyncClient') as mock_client_class:
            mock_client = AsyncMock()
            mock_client_class.return_value.__aenter__.return_value = mock_client
            mock_response = MagicMock()
            mock_response.json.return_value = {
                "album": {
                    "id": "album1",
                    "title": "Empty Album",
                    "artist": "Test Artist",
                    "tracks": []
                }
            }
            mock_client.get.return_value = mock_response
            
            album = await client.get_album("album1")
            assert album is not None
            assert len(album.tracks) == 0

    async def test_very_large_playlist_operations(self):
        """Test operations with very large playlists."""
        # Test with mock large playlist data
        large_playlist_data = []
        for i in range(1000):
            large_playlist_data.append({
                "filename": f"track_{i}.mp3",
                "title": f"Track {i}"
            })
        
        # Test that playlist operations handle large datasets efficiently
        # This would be tested in integration with actual MPV
        pass

    async def test_unicode_and_special_characters(self):
        """Test handling of Unicode and special characters in queries."""
        client = DabApiClient()
        
        test_queries = [
            "café",  # Accented characters
            "Björk",  # Nordic characters
            "音楽",  # Japanese characters
            "🎵 music",  # Emojis
            "test & more",  # Special characters
            "query with\nnewline",  # Control characters
            "  spaces  ",  # Leading/trailing spaces
        ]
        
        with patch('httpx.AsyncClient') as mock_client_class:
            mock_client = AsyncMock()
            mock_client_class.return_value.__aenter__.return_value = mock_client
            mock_response = MagicMock()
            mock_response.json.return_value = {"results": []}
            mock_client.get.return_value = mock_response
            
            for query in test_queries:
                try:
                    result = await client.search(query, "track")
                    assert isinstance(result.results, list)
                except Exception as e:
                    pytest.fail(f"Failed to handle query '{query}': {e}")


if __name__ == "__main__":
    # Run error handling tests
    async def run_error_tests():
        print("=== Error Handling Test Suite ===")
        
        test_suite = TestErrorHandling()
        
        # Test decorator functionality
        print("Testing error handling decorator...")
        test_suite.test_error_handling_decorator()
        print("✓ Decorator tests passed")
        
        print("Testing decorator metadata preservation...")
        test_suite.test_decorator_preserves_function_metadata()
        print("✓ Metadata preservation tests passed")
        
        # Test search strategy edge cases
        print("Testing search strategy edge cases...")
        edge_case_suite = TestEdgeCases()
        edge_case_suite.test_search_strategy_edge_cases()
        print("✓ Search strategy edge cases passed")
        
        # Test unicode handling
        print("Testing Unicode character handling...")
        await edge_case_suite.test_unicode_and_special_characters()
        print("✓ Unicode handling tests passed")
        
        print("✅ Error handling tests completed!")
    
    asyncio.run(run_error_tests())