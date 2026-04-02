import argparse
import os
import time
from datetime import datetime, timedelta

from dotenv import load_dotenv
import spotipy
from spotipy.oauth2 import SpotifyOAuth

load_dotenv()

SOURCE_PLAYLIST_NAME = "Lions On the Beach"
TARGET_PLAYLIST_NAME = "Latest Lions On the Beach"


def create_client():
    return spotipy.Spotify(
        auth_manager=SpotifyOAuth(
            client_id=os.getenv("SPOTIPY_CLIENT_ID"),
            client_secret=os.getenv("SPOTIPY_CLIENT_SECRET"),
            redirect_uri=os.getenv("SPOTIPY_REDIRECT_URI"),
            scope="playlist-modify-public",
        ),
        retries=3,
        backoff_factor=0.5,
        status_forcelist=(429, 500, 502, 503, 504),
    )


def api_call(func, *args, **kwargs):
    """Call a Spotify API function with manual rate-limit fallback."""
    while True:
        try:
            return func(*args, **kwargs)
        except spotipy.exceptions.SpotifyException as e:
            if e.http_status == 429:
                retry_after = int(e.headers.get("Retry-After", 5)) if e.headers else 5
                print(f"  Rate limited, waiting {retry_after}s...")
                time.sleep(retry_after)
            else:
                raise


def get_all_items(sp, results):
    """Paginate through all items in a paged Spotify response."""
    items = results["items"]
    while results["next"]:
        results = api_call(sp.next, results)
        items.extend(results["items"])
    return items


def parse_release_date(date_str):
    """Parse Spotify release dates (YYYY, YYYY-MM, or YYYY-MM-DD)."""
    for fmt in ("%Y-%m-%d", "%Y-%m", "%Y"):
        try:
            return datetime.strptime(date_str, fmt)
        except ValueError:
            continue
    return None


def find_playlist(sp, user_id, name):
    """Find a playlist by name among the current user's playlists."""
    results = api_call(sp.current_user_playlists, limit=50)
    for playlist in get_all_items(sp, results):
        if playlist["name"] == name:
            return playlist
    return None


def get_artists_from_playlist(sp, playlist_id):
    """Extract unique artists from all tracks in a playlist."""
    artists = {}
    results = api_call(sp.playlist_items, playlist_id, limit=100)
    for item in get_all_items(sp, results):
        track = item.get("track")
        if not track:
            continue
        for artist in track.get("artists", []):
            if artist["id"] not in artists:
                artists[artist["id"]] = artist["name"]
    return artists


def get_recent_releases(sp, artist_id, cutoff_date):
    """Get an artist's albums and singles released after cutoff_date."""
    releases = []
    results = api_call(
        sp.artist_albums, artist_id, include_groups="album,single", limit=50
    )
    for album in get_all_items(sp, results):
        release_date = parse_release_date(album.get("release_date", ""))
        if release_date and release_date >= cutoff_date:
            releases.append(album)
    return releases


def get_tracks_for_release(sp, album):
    """Get track(s) from a release. If >1 track, return the most popular one."""
    results = api_call(sp.album_tracks, album["id"], limit=50)
    all_tracks = get_all_items(sp, results)
    track_ids = [t["id"] for t in all_tracks if t.get("id")]
    if not track_ids:
        return [], None

    if len(track_ids) == 1:
        return [all_tracks[0]["uri"]], None

    # Multiple tracks: batch-fetch full objects to get popularity, pick best
    best_track = None
    for i in range(0, len(track_ids), 50):
        batch = track_ids[i : i + 50]
        full_tracks = api_call(sp.tracks, batch)["tracks"]
        for track in full_tracks:
            if track and (
                best_track is None
                or track.get("popularity", 0) > best_track.get("popularity", 0)
            ):
                best_track = track
    return [best_track["uri"]] if best_track else [], best_track


def create_or_clear_playlist(sp, user_id, name):
    """Find existing playlist and clear it, or create a new one."""
    playlist = find_playlist(sp, user_id, name)
    if playlist:
        api_call(sp.playlist_replace_items, playlist["id"], [])
        print(f"Cleared existing playlist: {name}")
        return playlist["id"]

    playlist = api_call(
        sp.user_playlist_create, user_id, name, public=True,
        description="Auto-generated: latest releases from source playlist artists",
    )
    print(f"Created new playlist: {name}")
    return playlist["id"]


def add_tracks_to_playlist(sp, playlist_id, track_uris):
    """Add tracks in batches of 100."""
    for i in range(0, len(track_uris), 100):
        batch = track_uris[i : i + 100]
        api_call(sp.playlist_add_items, playlist_id, batch)


def main():
    parser = argparse.ArgumentParser(
        description="Create a Spotify playlist with recent releases from a source playlist's artists."
    )
    parser.add_argument(
        "--weeks", type=int, default=4,
        help="Number of weeks to look back for new releases (default: 4)",
    )
    args = parser.parse_args()

    sp = create_client()

    me = api_call(sp.current_user)
    user_id = me["id"]
    print(f"Logged in as {me.get('display_name', user_id)} ({user_id})")

    # Phase 2: Find source playlist & extract artists
    source = find_playlist(sp, user_id, SOURCE_PLAYLIST_NAME)
    if not source:
        print(f"Source playlist '{SOURCE_PLAYLIST_NAME}' not found.")
        return

    print(f"Found source playlist: {source['name']} ({source['tracks']['total']} tracks)")

    artists = get_artists_from_playlist(sp, source["id"])
    print(f"Found {len(artists)} unique artists")

    # Phase 3: Query recent releases
    cutoff_date = datetime.now() - timedelta(weeks=args.weeks)
    print(f"Looking for releases after {cutoff_date.strftime('%Y-%m-%d')}")

    seen_album_ids = set()
    all_releases = []
    for artist_id, artist_name in artists.items():
        releases = get_recent_releases(sp, artist_id, cutoff_date)
        for release in releases:
            if release["id"] not in seen_album_ids:
                seen_album_ids.add(release["id"])
                release["_artist_name"] = artist_name
                all_releases.append(release)

    print(f"Found {len(all_releases)} recent releases")

    # Phase 4: Collect tracks
    track_uris = []
    seen_uris = set()
    for release in all_releases:
        name = release["name"]
        artist = release["_artist_name"]
        release_type = release.get("album_type", "single")

        uris, picked = get_tracks_for_release(sp, release)
        new_uris = [u for u in uris if u not in seen_uris]
        seen_uris.update(new_uris)
        track_uris.extend(new_uris)

        if not new_uris:
            print(f"  {release_type.title():7s} {name} by {artist} -> skipped (duplicate or empty)")
        elif picked:
            print(f"  {release_type.title():7s} {name} by {artist} -> {picked['name']} (popularity: {picked.get('popularity', '?')})")
        else:
            print(f"  {release_type.title():7s} {name} by {artist} -> 1 track")

    print(f"\nTotal tracks to add: {len(track_uris)}")

    if not track_uris:
        print("No new tracks found. Skipping playlist creation.")
        return

    # Phase 5: Create/update target playlist
    target_id = create_or_clear_playlist(sp, user_id, TARGET_PLAYLIST_NAME)
    add_tracks_to_playlist(sp, target_id, track_uris)
    print(f"Done! Added {len(track_uris)} tracks to '{TARGET_PLAYLIST_NAME}'")


if __name__ == "__main__":
    main()