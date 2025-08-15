from typing import Literal
from typing import Union

import httpx
from pydantic import BaseModel
from pydantic import Field

API_BASE_URL = "https://dab.yeet.su/api"

# Pydantic Models based on the OpenAPI specification


class Track(BaseModel):
    id: str
    title: str
    artist: str
    artist_id: str | None = Field(None, alias="artistId")
    album_title: str | None = Field(None, alias="albumTitle")
    album_cover: str | None = Field(None, alias="albumCover")
    album_id: str | None = Field(None, alias="albumId")
    duration: int | None = None

    # Add a type literal for discriminating the union
    type: Literal["track"] = "track"


class Album(BaseModel):
    id: str
    title: str
    artist: str
    cover: str | None = None
    track_count: int | None = Field(None, alias="trackCount")
    tracks: list[Track] = []

    # Add a type literal for discriminating the union
    type: Literal["album"] = "album"


class Artist(BaseModel):
    id: str
    name: str
    image: str | None = None

    # Add a type literal for discriminating the union
    type: Literal["artist"] = "artist"


# The actual response for /album/{id} is {"album": Album}
class AlbumResponse(BaseModel):
    album: Album


# The search result is a mix of types
SearchResultItem = Union[Track, Album, Artist]


class SearchResponse(BaseModel):
    results: list[SearchResultItem] = []


class StreamInfo(BaseModel):
    stream_url: str = Field(..., alias="url")


class DabApiClient:
    def __init__(self, base_url: str = API_BASE_URL, api_key: str | None = None):
        self.base_url = base_url
        self.api_key = api_key
        self.headers = {"User-Agent": "mcp-dabmusic/0.1.0"}
        if api_key:
            self.headers["Authorization"] = f"Bearer {api_key}"

    async def search(
        self, query: str, search_type: Literal["track", "album", "artist"]
    ) -> SearchResponse:
        endpoint = f"/search?q={query}&type={search_type}"
        async with httpx.AsyncClient() as client:
            try:
                response = await client.get(f"{self.base_url}{endpoint}", headers=self.headers)
                response.raise_for_status()
                data = response.json()

                print(
                    f"API response for {search_type} search: {len(data.get('tracks' if search_type == 'track' else 'albums' if search_type == 'album' else 'artists', []))} items"
                )

                # Process results based on search type
                processed_results = []

                if search_type == "track":
                    # For track searches, the API returns a "tracks" array
                    for item in data.get("tracks", []):
                        item["type"] = "track"
                        # Convert all ID fields to strings
                        if "id" in item:
                            item["id"] = str(item["id"])
                        if "artistId" in item:
                            item["artist_id"] = str(item["artistId"])
                            del item["artistId"]  # Remove the original field
                        if "albumId" in item:
                            item["album_id"] = str(item["albumId"])
                            del item["albumId"]  # Remove the original field
                        if "albumTitle" in item:
                            item["album_title"] = item["albumTitle"]
                            del item["albumTitle"]  # Remove the original field
                        if "albumCover" in item:
                            item["album_cover"] = item["albumCover"]
                            del item["albumCover"]  # Remove the original field
                        if "trackCount" in item:
                            item["track_count"] = item["trackCount"]
                            del item["trackCount"]  # Remove the original field
                        processed_results.append(Track(**item))
                elif search_type == "album":
                    # For album searches, process albums
                    for item in data.get("albums", []):
                        item["type"] = "album"
                        # Convert all ID fields to strings
                        if "id" in item:
                            item["id"] = str(item["id"])
                        if "artistId" in item:
                            item["artist_id"] = str(item["artistId"])
                            del item["artistId"]  # Remove the original field
                        if "trackCount" in item:
                            item["track_count"] = item["trackCount"]
                            del item["trackCount"]  # Remove the original field
                        processed_results.append(Album(**item))
                elif search_type == "artist":
                    # For artist searches, process artists
                    for item in data.get("artists", []):
                        item["type"] = "artist"
                        # Convert all ID fields to strings
                        if "id" in item:
                            item["id"] = str(item["id"])
                        processed_results.append(Artist(**item))

                print(f"Processed {len(processed_results)} {search_type}s")
                return SearchResponse(results=processed_results)
            except httpx.HTTPStatusError as e:
                print(f"HTTP error occurred: {e}")
                return SearchResponse()
            except Exception as e:
                print(f"An error occurred during search: {e}")
                return SearchResponse()

    async def get_album(self, album_id: str) -> Album | None:
        """Fetches an album and its tracks using the /album?albumId={id} endpoint."""
        endpoint = f"/album?albumId={album_id}"
        async with httpx.AsyncClient() as client:
            try:
                response = await client.get(f"{self.base_url}{endpoint}", headers=self.headers)
                response.raise_for_status()
                album_data = response.json().get("album")
                if not album_data:
                    return None

                # Process tracks - convert IDs to strings
                tracks = []
                for track in album_data.get("tracks", []):
                    track_copy = track.copy()
                    track_copy.update(
                        {
                            "id": str(track["id"]),
                            "artistId": str(track["artistId"]),
                            "albumId": str(track["albumId"]),
                            "type": "track",
                        }
                    )
                    tracks.append(Track(**track_copy))

                # Build album with processed tracks
                return Album(
                    id=str(album_data["id"]),
                    title=album_data["title"],
                    artist=album_data["artist"],
                    cover=album_data.get("cover"),
                    track_count=album_data.get("trackCount"),
                    tracks=tracks,
                    type="album",
                )
            except Exception as e:
                print(f"An error occurred while fetching album {album_id}: {e}")
                return None

    async def get_stream_url(self, track_id: str) -> str | None:
        endpoint = f"/stream?trackId={track_id}"
        async with httpx.AsyncClient() as client:
            try:
                response = await client.get(f"{self.base_url}{endpoint}", headers=self.headers)
                response.raise_for_status()
                data = response.json()
                return StreamInfo(**data).stream_url
            except Exception as e:
                print(f"An error occurred while getting stream URL: {e}")
                return None
