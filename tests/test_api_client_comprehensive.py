"""
Comprehensive API client tests for mcp-dabmusic DAB API integration.
Tests all core API functionality including search, stream URL fetching, and error handling.
"""
import asyncio
import pytest
from unittest.mock import AsyncMock, patch, MagicMock
import httpx

from mcp_dabmusic.dab_api import DabApiClient, Track, Album, Artist, SearchResponse


class TestDabApiClient:
    """Test suite for DAB API client functionality."""
    
    @pytest.fixture
    def client(self):
        """Create a fresh DabApiClient instance for each test."""
        return DabApiClient()
    
    @pytest.fixture
    def mock_httpx_client(self):
        """Mock httpx client for API calls."""
        mock_client = AsyncMock()
        return mock_client

    async def test_search_tracks_success(self, client, mock_httpx_client):
        """Test successful track search with valid response."""
        # Mock API response
        mock_response = MagicMock()
        mock_response.json.return_value = {
            "results": [
                {
                    "id": "track1",
                    "type": "track", 
                    "title": "Yellow",
                    "artist": "Coldplay",
                    "artistId": "artist1",
                    "albumTitle": "Parachutes",
                    "albumId": "album1",
                    "duration": 240
                },
                {
                    "id": "track2", 
                    "type": "track",
                    "title": "Fix You",
                    "artist": "Coldplay", 
                    "artistId": "artist1",
                    "albumTitle": "X&Y",
                    "albumId": "album2",
                    "duration": 295
                }
            ]
        }
        mock_httpx_client.get.return_value = mock_response
        
        with patch('httpx.AsyncClient', return_value=mock_httpx_client):
            results = await client.search("coldplay", "track")
        
        assert len(results.results) == 2
        assert results.results[0].id == "track1"
        assert results.results[0].title == "Yellow"
        assert results.results[0].artist == "Coldplay"
        assert results.results[0].type == "track"
        mock_httpx_client.get.assert_called_once_with(
            "https://dab.yeet.su/api/search",
            params={"query": "coldplay", "type": "track"}
        )

    async def test_search_albums_success(self, client, mock_httpx_client):
        """Test successful album search with valid response."""
        mock_response = MagicMock()
        mock_response.json.return_value = {
            "results": [
                {
                    "id": "album1",
                    "type": "album",
                    "title": "Parachutes", 
                    "artist": "Coldplay",
                    "cover": "https://example.com/cover.jpg",
                    "trackCount": 10
                }
            ]
        }
        mock_httpx_client.get.return_value = mock_response
        
        with patch('httpx.AsyncClient', return_value=mock_httpx_client):
            results = await client.search("parachutes", "album")
        
        assert len(results.results) == 1
        assert results.results[0].id == "album1"
        assert results.results[0].title == "Parachutes"
        assert results.results[0].type == "album"

    async def test_search_artists_success(self, client, mock_httpx_client):
        """Test successful artist search with valid response."""
        mock_response = MagicMock()
        mock_response.json.return_value = {
            "results": [
                {
                    "id": "artist1",
                    "type": "artist",
                    "name": "Coldplay",
                    "image": "https://example.com/artist.jpg"
                }
            ]
        }
        mock_httpx_client.get.return_value = mock_response
        
        with patch('httpx.AsyncClient', return_value=mock_httpx_client):
            results = await client.search("coldplay", "artist")
        
        assert len(results.results) == 1
        assert results.results[0].id == "artist1"
        assert results.results[0].name == "Coldplay"
        assert results.results[0].type == "artist"

    async def test_get_album_success(self, client, mock_httpx_client):
        """Test successful album details retrieval."""
        mock_response = MagicMock()
        mock_response.json.return_value = {
            "album": {
                "id": "album1",
                "title": "Parachutes",
                "artist": "Coldplay",
                "cover": "https://example.com/cover.jpg",
                "trackCount": 2,
                "tracks": [
                    {
                        "id": "track1",
                        "type": "track",
                        "title": "Yellow", 
                        "artist": "Coldplay",
                        "albumTitle": "Parachutes",
                        "duration": 240
                    },
                    {
                        "id": "track2",
                        "type": "track", 
                        "title": "Trouble",
                        "artist": "Coldplay",
                        "albumTitle": "Parachutes",
                        "duration": 270
                    }
                ]
            }
        }
        mock_httpx_client.get.return_value = mock_response
        
        with patch('httpx.AsyncClient', return_value=mock_httpx_client):
            album = await client.get_album("album1")
        
        assert album.id == "album1"
        assert album.title == "Parachutes"
        assert len(album.tracks) == 2
        assert album.tracks[0].title == "Yellow"
        mock_httpx_client.get.assert_called_once_with(
            "https://dab.yeet.su/api/album/album1"
        )

    async def test_get_stream_url_success(self, client, mock_httpx_client):
        """Test successful stream URL retrieval."""
        mock_response = MagicMock()
        mock_response.json.return_value = {
            "streamUrl": "https://cdn.example.com/track1.mp3"
        }
        mock_httpx_client.get.return_value = mock_response
        
        with patch('httpx.AsyncClient', return_value=mock_httpx_client):
            stream_url = await client.get_stream_url("track1")
        
        assert stream_url == "https://cdn.example.com/track1.mp3"
        mock_httpx_client.get.assert_called_once_with(
            "https://dab.yeet.su/api/track/track1/stream"
        )

    async def test_search_empty_results(self, client, mock_httpx_client):
        """Test search with no results."""
        mock_response = MagicMock()
        mock_response.json.return_value = {"results": []}
        mock_httpx_client.get.return_value = mock_response
        
        with patch('httpx.AsyncClient', return_value=mock_httpx_client):
            results = await client.search("nonexistent", "track")
        
        assert len(results.results) == 0

    async def test_search_invalid_type(self, client, mock_httpx_client):
        """Test search with invalid type parameter."""
        mock_response = MagicMock()
        mock_response.status_code = 400
        mock_response.raise_for_status.side_effect = httpx.HTTPStatusError(
            "Bad Request", request=MagicMock(), response=mock_response
        )
        mock_httpx_client.get.return_value = mock_response
        
        with patch('httpx.AsyncClient', return_value=mock_httpx_client):
            with pytest.raises(httpx.HTTPStatusError):
                await client.search("query", "invalid_type")

    async def test_get_album_not_found(self, client, mock_httpx_client):
        """Test album retrieval with non-existent ID."""
        mock_response = MagicMock()
        mock_response.status_code = 404
        mock_response.raise_for_status.side_effect = httpx.HTTPStatusError(
            "Not Found", request=MagicMock(), response=mock_response
        )
        mock_httpx_client.get.return_value = mock_response
        
        with patch('httpx.AsyncClient', return_value=mock_httpx_client):
            album = await client.get_album("nonexistent")
        
        assert album is None

    async def test_get_stream_url_not_found(self, client, mock_httpx_client):
        """Test stream URL retrieval with non-existent track ID.""" 
        mock_response = MagicMock()
        mock_response.status_code = 404
        mock_response.raise_for_status.side_effect = httpx.HTTPStatusError(
            "Not Found", request=MagicMock(), response=mock_response
        )
        mock_httpx_client.get.return_value = mock_response
        
        with patch('httpx.AsyncClient', return_value=mock_httpx_client):
            stream_url = await client.get_stream_url("nonexistent")
        
        assert stream_url is None

    async def test_network_error_handling(self, client, mock_httpx_client):
        """Test network error handling during API calls."""
        mock_httpx_client.get.side_effect = httpx.RequestError("Network error")
        
        with patch('httpx.AsyncClient', return_value=mock_httpx_client):
            with pytest.raises(httpx.RequestError):
                await client.search("query", "track")


if __name__ == "__main__":
    # Run basic functionality test
    async def basic_test():
        client = DabApiClient()
        
        print("=== DAB API Client Test Suite ===")
        
        try:
            # Test track search
            print("Testing track search...")
            track_results = await client.search("coldplay", "track")
            print(f"✓ Found {len(track_results.results)} tracks")
            
            # Test album search
            print("Testing album search...")
            album_results = await client.search("parachutes", "album")  
            print(f"✓ Found {len(album_results.results)} albums")
            
            # Test artist search
            print("Testing artist search...")
            artist_results = await client.search("coldplay", "artist")
            print(f"✓ Found {len(artist_results.results)} artists")
            
            # Test album details if we have results
            if album_results.results:
                album_id = album_results.results[0].id
                print(f"Testing album details for ID: {album_id}...")
                album = await client.get_album(album_id)
                if album:
                    print(f"✓ Album '{album.title}' has {len(album.tracks)} tracks")
                
                # Test stream URL if we have tracks
                if album and album.tracks:
                    track_id = album.tracks[0].id
                    print(f"Testing stream URL for track ID: {track_id}...")
                    stream_url = await client.get_stream_url(track_id)
                    if stream_url:
                        print(f"✓ Stream URL obtained: {stream_url[:50]}...")
            
            print("✅ All API client tests passed!")
            
        except Exception as e:
            print(f"❌ Test failed: {e}")
    
    asyncio.run(basic_test())