# Rippr

Rippr is a small Flask app for downloading videos through `yt-dlp`, with a static frontend included in the same server.

## What Changed

- Added a real health endpoint at `/api/health` and `/healthz`
- Added deploy-friendly runtime config through environment variables
- Removed the unnecessary `flask-cors` dependency
- Added clearer download validation and friendlier backend errors
- Added a bundled `ffmpeg` fallback via `imageio-ffmpeg`
- Added a Docker deployment path that includes `ffmpeg`
- Added a `Procfile` for hosts that already provide `ffmpeg`
- Added smoke tests for the app and deployment health surface

## Local Development

1. Create and activate a virtual environment:

```bash
python3 -m venv .venv
source .venv/bin/activate
```

2. Install dependencies:

```bash
pip install -r requirements.txt
```

3. Run the app:

```bash
python server.py
```

4. Open:

```text
http://localhost:5000
```

5. Run smoke tests:

```bash
python -m unittest discover -s tests -v
```

## Docker Run

```bash
docker build -t rippr .
docker run --rm -p 8000:8000 rippr
```

Then open `http://localhost:8000`.

## Deploy Notes

- The included `Dockerfile` is the safest deployment path because it installs `ffmpeg`.
- If you deploy with the `Procfile` instead of Docker, Rippr first tries the host `ffmpeg` and then falls back to the bundled binary from `imageio-ffmpeg`.
- MP3 conversion still requires `ffmpeg`, but the bundled fallback now covers most Python-hosted deployments.
- When `ffmpeg` is missing, Rippr can still try single-file video downloads, but some high-quality formats may be unavailable.
- Render deployment is preconfigured with [`render.yaml`](/Users/madhu/Downloads/ripper/render.yaml).
- For step-by-step deployment, see [`RENDER_DEPLOY.md`](/Users/madhu/Downloads/ripper/RENDER_DEPLOY.md).

## Environment Variables

- `PORT`: HTTP port, defaults to `5000`
- `HOST`: bind host, defaults to `0.0.0.0`
- `RIPPR_DOWNLOAD_DIR`: output folder for downloaded files
- `RIPPR_MAX_URL_LENGTH`: URL validation limit, defaults to `2048`
- `RIPPR_MAX_FILE_AGE_SECONDS`: downloaded file retention, defaults to `3600`
- `RIPPR_CLEANUP_INTERVAL_SECONDS`: cleanup loop interval, defaults to `600`
- `WEB_CONCURRENCY`: Gunicorn worker count in Docker/Procfile
- `GUNICORN_THREADS`: Gunicorn thread count in Docker/Procfile
- `GUNICORN_TIMEOUT`: Gunicorn request timeout in seconds
