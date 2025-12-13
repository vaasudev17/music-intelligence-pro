# Music Intelligence Web App (DSP-driven) — Scaffold

This project implements a functional scaffold for the system described in your project PDF. See the original project brief attached: fileciteturn0file0

## What is included
- `backend/` — FastAPI backend with endpoints:
  - `/upload-analyze` — upload one audio file; returns DSP features and an iTunes-based playlist
  - `/search-artist` — searches iTunes for up to 10 tracks for a query
  - `/dj-mix` — upload two audio files; returns a simple crossfaded MP3 mix
  - `/moodboard` — upload 3–5 files; returns a combined profile + candidate playlist
- `frontend/` — simple static UI (index.html, app.js, styles.css) that talks to the backend
- `backend/requirements.txt` — Python dependencies
- `backend/start.sh` — helper to start the server
- This README with setup + implementation notes.

## How to run (local, Linux/macOS)
1. Install system dependencies (ffmpeg required for audio processing):
   - Ubuntu/Debian: `sudo apt update && sudo apt install -y ffmpeg`
2. Create and activate a Python virtualenv (recommended):
   ```
   python3 -m venv venv
   source venv/bin/activate
   ```
3. Install Python dependencies:
   ```
   pip install -r backend/requirements.txt
   ```
   Note: `librosa` pulls heavy scientific packages; if install issues occur, try `pip install numpy` first, or use conda.

4. Start the backend:
   ```
   cd backend
   ./start.sh
   ```
   The API will be at `http://localhost:8000`.

5. Open the frontend:
   - Open `frontend/index.html` directly in your browser (it talks to `http://localhost:8000`) **or**
   - Serve the `frontend` folder with a static server (recommended) like `npx serve` or `python -m http.server 5500` and open the page.

## Notes on implementation & customization
- **DSP analysis** uses `librosa` (tempo, beats, chroma). The function is in `backend/app/dsp.py`. If `librosa` is not installed or fails, a fallback is used.
- **iTunes API** used is the public Apple iTunes Search API — no key required. We use it to fetch candidate tracks and previews.
- **DJ mix** uses `pydub` to normalize and crossfade. This is a simple rule-based blend; you can extend it with beat alignment (using beats from `librosa`) and tempo-stretching for professional results.
- **Moodboard** returns average BPM and candidate playlist; you can extend it to compute combined timbre, generate spectrogram visuals, and export an hour-long playlist file (`.m3u`).

## How this maps to your four options
1. **Add music & analyze** — `/upload-analyze` returns tempo, beats_count, chroma_mean and iTunes suggestions.
2. **Search singer** — `/search-artist` uses iTunes and returns up to 10 tracks.
3. **DJ song creation** — `/dj-mix` blends two files using pydub crossfade.
4. **Moodboard creation** — `/moodboard` analyzes multiple files and returns a blended profile + playlist.

## Next steps & improvements
- Implement a full similarity engine (compare MFCCs, spectral distance) and a DB of user tracks for Top-10 similarity results.
- Add beatmatching tempo-stretch using `librosa.effects.time_stretch` for seamless transitions.
- Add visualizations (wavesurfer.js, Chart.js) in the frontend for spectrograms, chroma maps, and beat grids.
- Persist extracted features to PostgreSQL or SQLite for faster re-use.
- Add user auth, session save/export (.m3u), and improved DJ tools (cuepoints, preview loop).

## Troubleshooting
- If pydub export to mp3 fails, ensure `ffmpeg` is installed and in PATH.
- If `librosa` install fails due to numpy/scipy compilation, use conda: `conda create -n music python=3.10 && conda activate music && conda install -c conda-forge librosa ffmpeg`.

Enjoy! The zip contains the full scaffold ready to expand into the full project described in the PDF.