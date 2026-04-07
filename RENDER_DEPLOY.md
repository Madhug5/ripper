# Render Deploy Guide (Docker)

This repo is ready for Render Docker deployment.

## 1. Create a Git repository and commit

```bash
cd /Users/madhu/Downloads/ripper
git init
git add .
git commit -m "Prepare Rippr for Render deployment"
```

## 2. Push to GitHub

Create a GitHub repo, then:

```bash
git branch -M main
git remote add origin <YOUR_GITHUB_REPO_URL>
git push -u origin main
```

## 3. Create Web Service in Render

1. Render Dashboard -> New -> Blueprint (recommended) or Web Service.
2. Connect your GitHub repo.
3. If using Blueprint, Render will read `render.yaml`.
4. Verify settings:
   - Runtime: Docker
   - Health Check Path: `/api/health`
   - Auto Deploy: enabled

## 4. Optional persistent downloads

If you want downloaded files to survive container restarts:

1. In Render service settings, add a disk mounted to `/app/downloads`.
2. Add env var: `RIPPR_DOWNLOAD_DIR=/app/downloads`.

If you skip this, downloads are ephemeral and can be lost on redeploy/restart.

## 5. Verify deployment

Run these checks after deploy:

- `GET /` returns the UI
- `GET /api/health` returns `status: "ok"`
- `GET /favicon.ico` returns `200`
- `POST /api/download` works for one MP4 and one MP3 sample URL
- `GET /server.py` returns `404`
