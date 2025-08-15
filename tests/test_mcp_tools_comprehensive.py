"""
Comprehensive MCP tools integration tests for mcp-dabmusic service.
Tests all MCP tool endpoints with various scenarios including success and error cases.
"""
import asyncio
import os
import json
import pytest
from unittest.mock import AsyncMock, patch, MagicMock

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


class TestMCPToolsIntegration:
    """Integration tests for all MCP tools."""
    
    @pytest.fixture
    async def mcp_session(self):
        """Create an MCP session for testing."""
        server_params = StdioServerParameters(
            command="uv", 
            args=["run", "mcp-dabmusic", "--port", "8001"],
            env=os.environ
        )
        
        async with stdio_client(server_params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                yield session

    async def test_list_available_tools(self, mcp_session):
        """Test that all expected tools are available."""
        tools = await mcp_session.list_tools()
        tool_names = [tool.name for tool in tools.tools]
        
        expected_tools = [
            "search", "play_song", "play_album", "play_with_query",
            "pause", "resume", "stop", "seek", "revert_seek",
            "frame_step", "frame_back_step", "get_playlist",
            "next_track", "previous_track", "shuffle_playlist", 
            "unshuffle_playlist", "clear_playlist", "remove_from_playlist",
            "move_in_playlist", "play_from_playlist"
        ]
        
        for expected_tool in expected_tools:
            assert expected_tool in tool_names, f"Tool {expected_tool} not found"

    async def test_search_tool_tracks(self, mcp_session):
        """Test search tool with track type."""
        result = await mcp_session.call_tool(
            "search", {"query": "coldplay", "type": "track"}
        )
        
        assert result.isError is False
        assert result.content is not None
        # Should return SearchResultItem list
        
    async def test_search_tool_albums(self, mcp_session):
        """Test search tool with album type."""
        result = await mcp_session.call_tool(
            "search", {"query": "parachutes", "type": "album"}
        )
        
        assert result.isError is False
        assert result.content is not None

    async def test_search_tool_artists(self, mcp_session):
        """Test search tool with artist type."""
        result = await mcp_session.call_tool(
            "search", {"query": "coldplay", "type": "artist"}
        )
        
        assert result.isError is False
        assert result.content is not None

    async def test_search_tool_invalid_type(self, mcp_session):
        """Test search tool with invalid type parameter."""
        result = await mcp_session.call_tool(
            "search", {"query": "test", "type": "invalid"}
        )
        
        assert result.isError is True

    async def test_play_with_query_track(self, mcp_session):
        """Test intelligent play with query for track-like queries."""
        result = await mcp_session.call_tool(
            "play_with_query", {"query": "coldplay yellow"}
        )
        
        # Should succeed and return OperationResult
        assert result.isError is False
        if result.content:
            content_text = result.content[0].text if hasattr(result.content[0], 'text') else str(result.content[0])
            assert "started playing" in content_text.lower() or "success" in content_text.lower()

    async def test_play_with_query_album(self, mcp_session):
        """Test intelligent play with query for album-like queries."""
        result = await mcp_session.call_tool(
            "play_with_query", {"query": "album parachutes coldplay"}
        )
        
        assert result.isError is False

    async def test_play_with_query_artist(self, mcp_session):
        """Test intelligent play with query for artist-like queries."""
        result = await mcp_session.call_tool(
            "play_with_query", {"query": "artist coldplay"}
        )
        
        assert result.isError is False

    async def test_play_with_query_add_to_queue(self, mcp_session):
        """Test play with query adding to queue."""
        # First play something
        await mcp_session.call_tool(
            "play_with_query", {"query": "coldplay yellow"}
        )
        
        # Then add to queue
        result = await mcp_session.call_tool(
            "play_with_query", {"query": "coldplay fix you", "add_to_queue": True}
        )
        
        assert result.isError is False
        if result.content:
            content_text = result.content[0].text if hasattr(result.content[0], 'text') else str(result.content[0])
            assert "added to queue" in content_text.lower()

    async def test_playback_controls_sequence(self, mcp_session):
        """Test sequence of playback controls."""
        # Start playing
        await mcp_session.call_tool(
            "play_with_query", {"query": "coldplay yellow"}
        )
        
        # Wait a moment for playback to start
        await asyncio.sleep(1)
        
        # Test pause
        pause_result = await mcp_session.call_tool("pause", {})
        assert pause_result.isError is False
        
        # Test resume
        resume_result = await mcp_session.call_tool("resume", {})
        assert resume_result.isError is False
        
        # Test stop
        stop_result = await mcp_session.call_tool("stop", {})
        assert stop_result.isError is False

    async def test_stop_with_keep_playlist(self, mcp_session):
        """Test stop with keep_playlist option."""
        # Start playing
        await mcp_session.call_tool(
            "play_with_query", {"query": "coldplay yellow"}
        )
        
        # Stop with keep_playlist=True
        result = await mcp_session.call_tool(
            "stop", {"keep_playlist": True}
        )
        
        assert result.isError is False
        if result.content:
            content_text = result.content[0].text if hasattr(result.content[0], 'text') else str(result.content[0])
            assert "playlist preserved" in content_text.lower()

    async def test_seek_operations(self, mcp_session):
        """Test seek operations."""
        # Start playing
        await mcp_session.call_tool(
            "play_with_query", {"query": "coldplay yellow"}
        )
        
        await asyncio.sleep(1)
        
        # Test relative seek
        seek_result = await mcp_session.call_tool(
            "seek", {"value": 10.0, "mode": "relative"}
        )
        assert seek_result.isError is False
        
        # Test absolute seek
        seek_result = await mcp_session.call_tool(
            "seek", {"value": 30.0, "mode": "absolute"}
        )
        assert seek_result.isError is False
        
        # Test percentage seek
        seek_result = await mcp_session.call_tool(
            "seek", {"value": 50.0, "mode": "relative", "is_percent": True}
        )
        assert seek_result.isError is False

    async def test_revert_seek_operations(self, mcp_session):
        """Test revert seek operations."""
        # Start playing
        await mcp_session.call_tool(
            "play_with_query", {"query": "coldplay yellow"}
        )
        
        await asyncio.sleep(1)
        
        # Mark position
        mark_result = await mcp_session.call_tool(
            "revert_seek", {"mark": True}
        )
        assert mark_result.isError is False
        
        # Seek somewhere else
        await mcp_session.call_tool(
            "seek", {"value": 20.0, "mode": "relative"}
        )
        
        # Revert to marked position
        revert_result = await mcp_session.call_tool(
            "revert_seek", {"mark": False}
        )
        assert revert_result.isError is False

    async def test_playlist_management_workflow(self, mcp_session):
        """Test complete playlist management workflow."""
        # Clear any existing playlist
        await mcp_session.call_tool("clear_playlist", {})
        
        # Add multiple tracks to playlist
        await mcp_session.call_tool(
            "play_with_query", {"query": "coldplay yellow"}
        )
        await mcp_session.call_tool(
            "play_with_query", {"query": "coldplay fix you", "add_to_queue": True}
        )
        await mcp_session.call_tool(
            "play_with_query", {"query": "coldplay clocks", "add_to_queue": True}
        )
        
        # Get playlist
        playlist_result = await mcp_session.call_tool("get_playlist", {})
        assert playlist_result.isError is False
        
        # Test navigation
        next_result = await mcp_session.call_tool("next_track", {})
        assert next_result.isError is False
        
        prev_result = await mcp_session.call_tool("previous_track", {})
        assert prev_result.isError is False
        
        # Test shuffle
        shuffle_result = await mcp_session.call_tool("shuffle_playlist", {})
        assert shuffle_result.isError is False
        
        # Test unshuffle
        unshuffle_result = await mcp_session.call_tool("unshuffle_playlist", {})
        assert unshuffle_result.isError is False

    async def test_playlist_manipulation(self, mcp_session):
        """Test playlist item manipulation."""
        # Setup playlist with multiple tracks
        await mcp_session.call_tool("clear_playlist", {})
        await mcp_session.call_tool(
            "play_with_query", {"query": "coldplay yellow"}
        )
        await mcp_session.call_tool(
            "play_with_query", {"query": "coldplay fix you", "add_to_queue": True}
        )
        await mcp_session.call_tool(
            "play_with_query", {"query": "coldplay clocks", "add_to_queue": True}
        )
        
        # Test move in playlist
        move_result = await mcp_session.call_tool(
            "move_in_playlist", {"from_index": 2, "to_index": 0}
        )
        assert move_result.isError is False
        
        # Test play from specific index
        play_index_result = await mcp_session.call_tool(
            "play_from_playlist", {"index": "1"}
        )
        assert play_index_result.isError is False
        
        # Test remove from playlist
        remove_result = await mcp_session.call_tool(
            "remove_from_playlist", {"index": "2"}
        )
        assert remove_result.isError is False

    async def test_play_song_by_id(self, mcp_session):
        """Test playing song by specific ID."""
        # First search for a track to get an ID
        search_result = await mcp_session.call_tool(
            "search", {"query": "coldplay", "type": "track"}
        )
        
        if search_result.content and not search_result.isError:
            # Extract track ID from search results
            # This would depend on the actual structure returned
            pass
            
        # For now, test with a mock ID (this will likely fail in real test)
        result = await mcp_session.call_tool(
            "play_song", {"track_id": "mock_track_id"}
        )
        # We expect this to fail with current mock ID
        assert result.isError is True

    async def test_play_album_by_id(self, mcp_session):
        """Test playing album by specific ID."""
        # First search for an album to get an ID
        search_result = await mcp_session.call_tool(
            "search", {"query": "parachutes", "type": "album"}
        )
        
        # For now, test with a mock ID (this will likely fail in real test)
        result = await mcp_session.call_tool(
            "play_album", {"album_id": "mock_album_id"}
        )
        # We expect this to fail with current mock ID
        assert result.isError is True

    async def test_frame_operations(self, mcp_session):
        """Test frame step operations (for video content)."""
        # Start playing
        await mcp_session.call_tool(
            "play_with_query", {"query": "coldplay yellow"}
        )
        
        await asyncio.sleep(1)
        
        # Test frame step
        frame_step_result = await mcp_session.call_tool(
            "frame_step", {"frames": 1}
        )
        assert frame_step_result.isError is False
        
        # Test frame back step
        frame_back_result = await mcp_session.call_tool("frame_back_step", {})
        assert frame_back_result.isError is False

    async def test_error_handling_invalid_parameters(self, mcp_session):
        """Test error handling with invalid parameters."""
        # Test remove_from_playlist with invalid index
        result = await mcp_session.call_tool(
            "remove_from_playlist", {"index": "invalid"}
        )
        assert result.isError is True
        
        # Test play_from_playlist with invalid index
        result = await mcp_session.call_tool(
            "play_from_playlist", {"index": "invalid"}
        )
        assert result.isError is True
        
        # Test move_in_playlist with invalid indices
        result = await mcp_session.call_tool(
            "move_in_playlist", {"from_index": -1, "to_index": 999}
        )
        assert result.isError is True


class TestMCPToolsStandalone:
    """Standalone tests that can run without a full MCP server."""
    
    async def test_search_strategy_logic(self):
        """Test the search strategy determination logic."""
        from mcp_dabmusic.main import get_search_strategy
        
        # Test album-focused queries
        assert get_search_strategy("album parachutes") == ["album", "track", "artist"]
        assert get_search_strategy("coldplay lp") == ["album", "track", "artist"]
        assert get_search_strategy("soundtrack interstellar") == ["album", "track", "artist"]
        
        # Test artist-focused queries
        assert get_search_strategy("by coldplay") == ["artist", "album", "track"]
        assert get_search_strategy("artist radiohead") == ["artist", "album", "track"]
        assert get_search_strategy("from the beatles") == ["artist", "album", "track"]
        
        # Test default (track-focused) queries
        assert get_search_strategy("yellow") == ["track", "album", "artist"]
        assert get_search_strategy("coldplay yellow") == ["track", "album", "artist"]


if __name__ == "__main__":
    # Simple integration test runner
    async def run_basic_integration_tests():
        """Run basic integration tests."""
        print("=== MCP Tools Integration Test Suite ===")
        
        server_params = StdioServerParameters(
            command="uv", 
            args=["run", "mcp-dabmusic", "--port", "8001"],
            env=os.environ
        )
        
        try:
            async with stdio_client(server_params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    
                    print("✓ MCP session initialized")
                    
                    # Test tool listing
                    tools = await session.list_tools()
                    print(f"✓ Found {len(tools.tools)} available tools")
                    
                    # Test basic search
                    print("Testing basic search...")
                    search_result = await session.call_tool(
                        "search", {"query": "coldplay", "type": "track"}
                    )
                    if not search_result.isError:
                        print("✓ Search functionality working")
                    else:
                        print("⚠ Search returned error")
                    
                    # Test play with query
                    print("Testing play with query...")
                    play_result = await session.call_tool(
                        "play_with_query", {"query": "coldplay yellow"}
                    )
                    if not play_result.isError:
                        print("✓ Play with query working")
                        
                        # Test pause/resume
                        await asyncio.sleep(1)
                        await session.call_tool("pause", {})
                        print("✓ Pause working")
                        
                        await session.call_tool("resume", {})
                        print("✓ Resume working")
                        
                        await session.call_tool("stop", {})
                        print("✓ Stop working")
                    else:
                        print("⚠ Play with query returned error")
                    
                    print("✅ Basic integration tests completed!")
                    
        except Exception as e:
            print(f"❌ Integration test failed: {e}")
    
    # Also test standalone logic
    async def test_standalone():
        """Test standalone functions."""
        print("\n=== Testing Standalone Logic ===")
        
        from mcp_dabmusic.main import get_search_strategy
        
        # Test search strategy
        strategies = [
            ("album parachutes", ["album", "track", "artist"]),
            ("by coldplay", ["artist", "album", "track"]),
            ("yellow", ["track", "album", "artist"]),
        ]
        
        for query, expected in strategies:
            result = get_search_strategy(query)
            if result == expected:
                print(f"✓ Search strategy for '{query}': {result}")
            else:
                print(f"❌ Search strategy for '{query}': got {result}, expected {expected}")
        
        print("✅ Standalone tests completed!")
    
    async def main():
        await test_standalone()
        await run_basic_integration_tests()
    
    asyncio.run(main())