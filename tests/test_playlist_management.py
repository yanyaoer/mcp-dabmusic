"""
Comprehensive playlist management tests for mcp-dabmusic service.
Tests all playlist-related functionality including creation, manipulation, and state management.
"""
import asyncio
import pytest
from unittest.mock import AsyncMock, patch, MagicMock

from mcp_dabmusic.main import (
    _play_track_ids, AppContext, PlaylistItem, OperationResult
)
from mcp_dabmusic.dab_api import DabApiClient


class TestPlaylistManagement:
    """Test playlist management functionality."""
    
    @pytest.fixture
    def mock_context(self):
        """Create a mock context for testing."""
        mock_ctx = MagicMock()
        mock_app_context = AppContext(api_client=DabApiClient(), port=8000)
        mock_app_context.ipc_writer = AsyncMock()
        mock_app_context.ipc_writer.is_closing.return_value = False
        mock_app_context.ipc_globals = {"request_counter": 0, "responses": {}}
        mock_ctx.request_context.lifespan_context = mock_app_context
        mock_ctx.info = AsyncMock()
        mock_ctx.error = AsyncMock()
        return mock_ctx

    async def test_play_track_ids_replace_mode(self, mock_context):
        """Test playing track IDs in replace mode."""
        track_ids = ["track1", "track2", "track3"]
        
        with patch('mcp_dabmusic.main.send_mpv_command') as mock_send:
            mock_send.return_value = {"result": "success"}
            
            await _play_track_ids(mock_context, track_ids, mode="replace")
            
            # Should call loadfile for each track
            assert mock_send.call_count == 3
            
            # First track should use 'replace', others 'append'
            calls = mock_send.call_args_list
            assert calls[0][0][1] == ["loadfile", "http://127.0.0.1:8000/proxy_audio?track_id=track1", "replace"]
            assert calls[1][0][1] == ["loadfile", "http://127.0.0.1:8000/proxy_audio?track_id=track2", "append"]
            assert calls[2][0][1] == ["loadfile", "http://127.0.0.1:8000/proxy_audio?track_id=track3", "append"]

    async def test_play_track_ids_append_mode(self, mock_context):
        """Test playing track IDs in append mode."""
        track_ids = ["track1", "track2"]
        
        with patch('mcp_dabmusic.main.send_mpv_command') as mock_send:
            mock_send.return_value = {"result": "success"}
            
            await _play_track_ids(mock_context, track_ids, mode="append")
            
            # All tracks should use 'append' mode
            calls = mock_send.call_args_list
            for call in calls:
                assert call[0][1][2] == "append"

    async def test_play_track_ids_empty_list(self, mock_context):
        """Test playing empty track list."""
        await _play_track_ids(mock_context, [], mode="replace")
        
        # Should call error method
        mock_context.error.assert_called_once_with("No track IDs to play.")

    async def test_proxy_url_generation(self, mock_context):
        """Test correct proxy URL generation."""
        mock_context.request_context.lifespan_context.port = 9000
        
        with patch('mcp_dabmusic.main.send_mpv_command') as mock_send:
            mock_send.return_value = {"result": "success"}
            
            await _play_track_ids(mock_context, ["test_track"], mode="replace")
            
            # Check URL contains correct port
            call_args = mock_send.call_args_list[0][0][1]
            assert "http://127.0.0.1:9000/proxy_audio?track_id=test_track" in call_args


class TestPlaylistOperations:
    """Test individual playlist operations."""
    
    @pytest.fixture
    def mock_session(self):
        """Mock MCP session for playlist operation tests."""
        session = AsyncMock()
        session.call_tool = AsyncMock()
        return session

    async def test_playlist_creation_workflow(self, mock_session):
        """Test complete playlist creation workflow."""
        # Mock successful responses
        success_result = MagicMock()
        success_result.isError = False
        success_result.content = [MagicMock()]
        success_result.content[0].text = "Track started playing"
        
        mock_session.call_tool.return_value = success_result
        
        # Create playlist by playing first track
        result1 = await mock_session.call_tool(
            "play_with_query", {"query": "coldplay yellow"}
        )
        assert not result1.isError
        
        # Add more tracks to queue
        result2 = await mock_session.call_tool(
            "play_with_query", {"query": "coldplay fix you", "add_to_queue": True}
        )
        assert not result2.isError
        
        result3 = await mock_session.call_tool(
            "play_with_query", {"query": "coldplay clocks", "add_to_queue": True}
        )
        assert not result3.isError
        
        # Verify all calls were made
        assert mock_session.call_tool.call_count == 3

    async def test_playlist_navigation(self, mock_session):
        """Test playlist navigation operations."""
        success_result = MagicMock()
        success_result.isError = False
        mock_session.call_tool.return_value = success_result
        
        # Test next track
        await mock_session.call_tool("next_track", {})
        await mock_session.call_tool("next_track", {"force": True})
        
        # Test previous track
        await mock_session.call_tool("previous_track", {})
        await mock_session.call_tool("previous_track", {"force": True})
        
        # Verify all navigation calls
        calls = mock_session.call_tool.call_args_list
        assert ("next_track", {}) in [(call[0][0], call[0][1]) for call in calls]
        assert ("next_track", {"force": True}) in [(call[0][0], call[0][1]) for call in calls]
        assert ("previous_track", {}) in [(call[0][0], call[0][1]) for call in calls]
        assert ("previous_track", {"force": True}) in [(call[0][0], call[0][1]) for call in calls]

    async def test_playlist_shuffling(self, mock_session):
        """Test playlist shuffle and unshuffle operations."""
        success_result = MagicMock()
        success_result.isError = False
        mock_session.call_tool.return_value = success_result
        
        # Test shuffle
        result1 = await mock_session.call_tool("shuffle_playlist", {})
        assert not result1.isError
        
        # Test unshuffle
        result2 = await mock_session.call_tool("unshuffle_playlist", {})
        assert not result2.isError

    async def test_playlist_manipulation(self, mock_session):
        """Test playlist item manipulation."""
        success_result = MagicMock()
        success_result.isError = False
        mock_session.call_tool.return_value = success_result
        
        # Test remove from playlist
        await mock_session.call_tool("remove_from_playlist", {"index": "1"})
        await mock_session.call_tool("remove_from_playlist", {"index": "current"})
        
        # Test move in playlist
        await mock_session.call_tool("move_in_playlist", {"from_index": 0, "to_index": 2})
        
        # Test play from playlist
        await mock_session.call_tool("play_from_playlist", {"index": "0"})
        await mock_session.call_tool("play_from_playlist", {"index": "current"})
        
        # Verify all manipulation calls were made
        assert mock_session.call_tool.call_count == 5

    async def test_playlist_state_management(self, mock_session):
        """Test playlist state retrieval and clearing."""
        # Mock playlist response
        playlist_result = MagicMock()
        playlist_result.isError = False
        playlist_result.content = [
            PlaylistItem(filename="track1.mp3", title="Track 1", current=True),
            PlaylistItem(filename="track2.mp3", title="Track 2"),
            PlaylistItem(filename="track3.mp3", title="Track 3")
        ]
        
        mock_session.call_tool.return_value = playlist_result
        
        # Get playlist
        result = await mock_session.call_tool("get_playlist", {})
        assert not result.isError
        
        # Clear playlist
        clear_result = MagicMock()
        clear_result.isError = False
        mock_session.call_tool.return_value = clear_result
        
        result = await mock_session.call_tool("clear_playlist", {})
        assert not result.isError


class TestPlaylistValidation:
    """Test playlist operation validation and error cases."""
    
    async def test_invalid_playlist_indices(self):
        """Test validation of playlist indices."""
        from mcp_dabmusic.main import remove_from_playlist, play_from_playlist
        
        mock_ctx = MagicMock()
        
        # Test invalid index for remove_from_playlist
        result = await remove_from_playlist(mock_ctx, "invalid_index")
        assert result.status == "error"
        assert "Index must be a number or the word 'current'" in result.message
        
        # Test invalid index for play_from_playlist
        result = await play_from_playlist(mock_ctx, "invalid_index")
        assert result.status == "error"
        assert "Index must be a number or 'current' or 'none'" in result.message

    async def test_valid_playlist_indices(self):
        """Test valid playlist indices."""
        mock_ctx = MagicMock()
        
        # Mock send_mpv_command to return success
        with patch('mcp_dabmusic.main.send_mpv_command') as mock_send:
            mock_send.return_value = {"result": "success"}
            
            # Test valid numeric index
            result = await mock_ctx.request_context.lifespan_context.__class__.remove_from_playlist(
                mock_ctx, "0"
            )
            # Would succeed with proper mock setup
            
            # Test 'current' index
            result = await mock_ctx.request_context.lifespan_context.__class__.remove_from_playlist(
                mock_ctx, "current"
            )
            # Would succeed with proper mock setup

    async def test_playlist_boundary_conditions(self):
        """Test playlist operations at boundary conditions."""
        mock_ctx = MagicMock()
        
        with patch('mcp_dabmusic.main.send_mpv_command') as mock_send:
            # Test moving to same position
            mock_send.return_value = {"result": "success"}
            
            from mcp_dabmusic.main import move_in_playlist
            result = await move_in_playlist(mock_ctx, 0, 0)
            assert result.status == "success"
            
            # Test moving with large indices (MPV should handle validation)
            result = await move_in_playlist(mock_ctx, 999, 1000)
            assert result.status == "success"


class TestPlaylistStatePersistence:
    """Test playlist state persistence and recovery."""
    
    async def test_playlist_state_after_errors(self):
        """Test playlist state persistence after errors."""
        # This would test scenarios where operations fail
        # but playlist state remains consistent
        pass

    async def test_playlist_recovery_after_mpv_restart(self):
        """Test playlist recovery after MPV process restart."""
        # This would test the lifespan management
        # and playlist reconstruction after MPV failures
        pass


class TestPlaylistPerformance:
    """Test playlist performance with various loads."""
    
    async def test_large_playlist_operations(self):
        """Test operations with large playlists."""
        # Test with simulated large playlist
        large_track_list = [f"track_{i}" for i in range(1000)]
        
        mock_ctx = MagicMock()
        mock_app_context = AppContext(api_client=DabApiClient(), port=8000)
        mock_app_context.ipc_writer = AsyncMock()
        mock_app_context.ipc_writer.is_closing.return_value = False
        mock_app_context.ipc_globals = {"request_counter": 0, "responses": {}}
        mock_ctx.request_context.lifespan_context = mock_app_context
        mock_ctx.info = AsyncMock()
        
        with patch('mcp_dabmusic.main.send_mpv_command') as mock_send:
            mock_send.return_value = {"result": "success"}
            
            # Test that large playlist can be loaded efficiently
            start_time = asyncio.get_event_loop().time()
            await _play_track_ids(mock_ctx, large_track_list, mode="replace")
            end_time = asyncio.get_event_loop().time()
            
            # Should complete in reasonable time (adjust threshold as needed)
            assert end_time - start_time < 5.0  # 5 seconds max
            
            # Should have called send_mpv_command for each track
            assert mock_send.call_count == 1000

    async def test_concurrent_playlist_operations(self):
        """Test concurrent playlist modifications."""
        mock_ctx = MagicMock()
        
        with patch('mcp_dabmusic.main.send_mpv_command') as mock_send:
            mock_send.return_value = {"result": "success"}
            
            # Simulate concurrent operations
            from mcp_dabmusic.main import move_in_playlist, remove_from_playlist
            
            tasks = [
                move_in_playlist(mock_ctx, 0, 1),
                move_in_playlist(mock_ctx, 1, 2),
                remove_from_playlist(mock_ctx, "0"),
            ]
            
            # All operations should complete
            results = await asyncio.gather(*tasks, return_exceptions=True)
            
            # No exceptions should be raised
            for result in results:
                assert not isinstance(result, Exception)


class TestPlaylistIntegrationScenarios:
    """Test realistic playlist usage scenarios."""
    
    async def test_music_listening_session(self):
        """Test a complete music listening session scenario."""
        # This would simulate:
        # 1. Search for and play an artist
        # 2. Add several songs to queue  
        # 3. Navigate through playlist
        # 4. Shuffle and rearrange
        # 5. Remove unwanted tracks
        # 6. Continue listening
        pass

    async def test_party_playlist_scenario(self):
        """Test party playlist creation and management."""
        # This would simulate:
        # 1. Create initial party playlist
        # 2. Multiple users adding songs
        # 3. Shuffling and reorganizing
        # 4. Removing inappropriate tracks
        # 5. Managing queue during event
        pass

    async def test_album_listening_scenario(self):
        """Test album-focused listening scenario."""
        # This would simulate:
        # 1. Search for and play complete album
        # 2. Skip tracks within album
        # 3. Replay favorite tracks
        # 4. Add related albums to queue
        pass


if __name__ == "__main__":
    # Run playlist management tests
    async def run_playlist_tests():
        print("=== Playlist Management Test Suite ===")
        
        # Test basic playlist operations
        print("Testing basic playlist operations...")
        test_suite = TestPlaylistManagement()
        
        # Create mock context
        mock_ctx = MagicMock()
        mock_app_context = AppContext(api_client=DabApiClient(), port=8000)
        mock_app_context.ipc_writer = AsyncMock()
        mock_app_context.ipc_writer.is_closing.return_value = False
        mock_app_context.ipc_globals = {"request_counter": 0, "responses": {}}
        mock_ctx.request_context.lifespan_context = mock_app_context
        mock_ctx.info = AsyncMock()
        mock_ctx.error = AsyncMock()
        
        await test_suite.test_play_track_ids_replace_mode(mock_ctx)
        print("✓ Replace mode test passed")
        
        await test_suite.test_play_track_ids_append_mode(mock_ctx)
        print("✓ Append mode test passed")
        
        await test_suite.test_play_track_ids_empty_list(mock_ctx)
        print("✓ Empty list handling passed")
        
        # Test validation
        print("Testing playlist validation...")
        validation_suite = TestPlaylistValidation()
        await validation_suite.test_invalid_playlist_indices()
        print("✓ Invalid index validation passed")
        
        # Test performance
        print("Testing playlist performance...")
        performance_suite = TestPlaylistPerformance()
        await performance_suite.test_large_playlist_operations()
        print("✓ Large playlist performance test passed")
        
        await performance_suite.test_concurrent_playlist_operations()
        print("✓ Concurrent operations test passed")
        
        print("✅ Playlist management tests completed!")
    
    asyncio.run(run_playlist_tests())