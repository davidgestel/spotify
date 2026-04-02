# Spotify New Releases Playlist Builder

A small Python app that builds a Spotify playlist of recent releases from artists in a source playlist.

## What it does

- Reads all artists from a source playlist
- Finds each artist's releases from the last X weeks (default: 4)
- For each release:
  - If it has 1 track, includes that track
  - If it has more than 1 track, includes the track with the highest Spotify popularity score (used as a proxy for plays)
- Creates or refreshes a target playlist with the selected tracks
- Handles Spotify API rate limits with retry + backoff and 429 fallback waits

## Requirements

- Python 3.9+
- A Spotify app (Client ID, Client Secret, Redirect URI)

## Install

```bash
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt
```

## Configure

Create a `.env` file based on `example.env`:

```env
SPOTIPY_CLIENT_ID=your_client_id
SPOTIPY_CLIENT_SECRET=your_client_secret
SPOTIPY_REDIRECT_URI=https://127.0.0.1/callback
```

## Run

Default lookback is 4 weeks:

```bash
.venv/Scripts/python app.py
```

Custom lookback window:

```bash
.venv/Scripts/python app.py --weeks 8
```

## Current defaults in code

- Source playlist name: `Lions On the Beach`
- Target playlist name: `Latest Lions On the Beach`

Update those constants in `app.py` if needed.

## Notes

- The app clears the target playlist before adding new tracks, so each run is idempotent.
- Spotify's API does not expose raw play counts; track `popularity` (0-100) is used instead.
- On first run, Spotify OAuth opens a browser flow to authorize access.
