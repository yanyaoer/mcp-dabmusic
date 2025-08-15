"""
Legacy API client test - basic functionality testing.
For comprehensive testing, see test_api_client_comprehensive.py
"""
import asyncio
import sys
from pathlib import Path

# Add project root to path for imports
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from mcp_dabmusic.dab_api import DabApiClient

async def test_api_client():
    client = DabApiClient()
    
    print("--- Testing track search ---")
    track_results = await client.search("coldplay", "track")
    print(f"Found {len(track_results.results)} tracks")
    
    for i, track in enumerate(track_results.results[:3]):  # Print first 3 tracks
        print(f"{i+1}. {track.title} by {track.artist} (ID: {track.id})")
    
    print("\n--- Testing album search ---")
    album_results = await client.search("parachutes", "album")
    print(f"Found {len(album_results.results)} albums")
    
    for i, album in enumerate(album_results.results[:3]):  # Print first 3 albums
        print(f"{i+1}. {album.title} by {album.artist} (ID: {album.id})")

if __name__ == "__main__":
    asyncio.run(test_api_client())