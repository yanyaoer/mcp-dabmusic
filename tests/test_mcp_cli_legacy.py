"""
Legacy MCP CLI test - basic integration testing.
For comprehensive testing, see test_mcp_tools_comprehensive.py
"""

import asyncio
import os
import sys
from pathlib import Path

# Add project root to path for imports
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from mcp import ClientSession
from mcp import StdioServerParameters
from mcp.client.stdio import stdio_client


async def client():
    server_params = StdioServerParameters(
        command="uv", args=["run", "mcp-dabmusic"], env=os.environ
    )
    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            print("Available tools:", [tool.name for tool in tools.tools])

            # Test the new play_with_query tool
            print("\n--- Testing play_with_query tool ---")
            query = os.environ.get("query", "coldplay yellow")
            print(f"Using query: {query}")

            try:
                play_result = await session.call_tool("play_with_query", {"query": query})
                print("Play with query result:", play_result)

                if play_result.content:
                    for content_item in play_result.content:
                        if hasattr(content_item, "text"):
                            print("Result:", content_item.text)
                        else:
                            print("Content item:", content_item)
                else:
                    print("No content in play result")

                # Wait a bit then test stop functionality
                print("\n--- Testing stop functionality ---")
                await asyncio.sleep(2)  # Let the music start playing

                stop_result = await session.call_tool("stop", {})
                print("Stop result:", stop_result)

                if stop_result.content:
                    for content_item in stop_result.content:
                        if hasattr(content_item, "text"):
                            print("Stop message:", content_item.text)

                # Test automatic switching by playing a different song
                print("\n--- Testing automatic switching ---")
                await asyncio.sleep(1)

                switch_result = await session.call_tool(
                    "play_with_query", {"query": "the beatles hey jude"}
                )
                print("Switch result:", switch_result)

                if switch_result.content:
                    for content_item in switch_result.content:
                        if hasattr(content_item, "text"):
                            print("Switch message:", content_item.text)

            except Exception as e:
                print(f"Error with play_with_query: {e}")

                # Fallback to the old method for comparison
                print("\n--- Fallback: Using traditional search + play ---")
                search_result = await session.call_tool(
                    "search",
                    {"query": query, "type": "track"},
                )
                print("Search result:", search_result)

                # Check if we have content
                if search_result.content:
                    # For track search, we expect structuredContent with a 'result' field
                    if (
                        hasattr(search_result, "structuredContent")
                        and "result" in search_result.structuredContent
                    ):
                        track_results = search_result.structuredContent["result"]
                        print(f"Found {len(track_results)} tracks")
                        if track_results:
                            first_track = track_results[0]
                            print(
                                f"First track: {first_track['title']} by {first_track['artist']} (ID: {first_track['id']})"
                            )

                            # Try to play the first track
                            print(f"\n--- Attempting to play track: {first_track['title']} ---")
                            try:
                                play_result = await session.call_tool(
                                    "play_song", {"track_id": first_track["id"]}
                                )
                                if play_result.content:
                                    print(
                                        "Play result:",
                                        play_result.content[0].text
                                        if hasattr(play_result.content[0], "text")
                                        else "No text content",
                                    )
                                else:
                                    print("Play result: No content")
                            except Exception as e:
                                print(f"Error playing track: {e}")
                    else:
                        print("No structured content in track search result")
                else:
                    print("No content in track search result")


if __name__ == "__main__":
    asyncio.run(client())
