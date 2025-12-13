# backend/app/main.py
"""
Music Intelligence API - corrected full main.py

Features:
- /upload-analyze: analyze uploaded file, compute MFCC, search iTunes,
  download small preview clips (async + limited concurrency), compute MFCCs
  for previews (cached) and return a ranked similar_playlist (top N) plus
  a fallback itunes_playlist.
- /search-artist: simple iTunes search (10 results).
- /dj-mix: accepts two uploads and returns a generated DJ mix file. Tries to
  use .dsp.generate_dj_mix if present; otherwise uses a fast crossfade fallback.
- /moodboard: analyzes uploaded files and returns a collage of artwork images
  (artwork URL + dominant color + title/artist/previewUrl).
- /ping: health check
"""

import asyncio
import aiohttp
import hashlib
import json
import os
import sys
import tempfile
import traceback
import uuid
from io import BytesIO
from pathlib import Path
from typing import Optional

import numpy as np
import requests
import uvicorn
from fastapi import FastAPI, File, Form, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from PIL import Image

# DSP functions: your dsp.py should implement analyze_file, compute_mfcc_mean, cosine_similarity
# If you have generate_dj_mix in dsp.py we will prefer it; otherwise use fallback mix
try:
    from .dsp import analyze_file, compute_mfcc_mean, cosine_similarity, generate_dj_mix as dsp_generate_dj_mix
except Exception:
    # bring in the analyze_file and compute_mfcc_mean names as placeholders if dsp missing
    from .dsp import analyze_file, compute_mfcc_mean, cosine_similarity  # will raise if dsp missing
    dsp_generate_dj_mix = None

# Fallback DJ mix implementation using pydub (fast crossfade)
def generate_dj_mix_crossfade(path1: str, path2: str, out_dir: Optional[str] = None, crossfade_ms: int = 8000):
    """
    Simple crossfade mix using pydub. Returns path to mixed mp3 or None on failure.
    Requires pydub and ffmpeg installed on the system.
    """
    try:
        from pydub import AudioSegment
    except Exception as e:
        print("[dj-fallback] pydub not available:", e, file=sys.stderr)
        return None

    try:
        a1 = AudioSegment.from_file(path1)
        a2 = AudioSegment.from_file(path2)

        # make both tracks the same sample width/channels if needed
        # keep a2 start trimmed so we can crossfade at half length of shorter track
        # create a simple sequence: play a1 until near end, then crossfade into a2, then append rest of a2
        len1 = len(a1)
        len2 = len(a2)
        # crossfade position: end of a1 - crossfade_ms (but at least 2s before)
        pos = max(int(len1 - crossfade_ms), int(len1 * 0.4))
        pos = min(pos, len1 - 1000)
        # if pos negative, just crossfade at half of a1
        if pos < 0:
            pos = int(len1 / 2)

        part1 = a1[:pos]
        tail1 = a1[pos:]
        # crossfade tail1 with a2 start
        mix = part1.append(a2, crossfade=crossfade_ms)
        # optionally append remainder of a2 if any (already appended by append)
        out_name = f"mix_{uuid.uuid4().hex}.mp3"
        out_dir = out_dir or os.path.dirname(path1) or "."
        out_path = os.path.join(out_dir, out_name)
        mix.export(out_path, format="mp3")
        return out_path
    except Exception as e:
        print("[dj-fallback] error creating crossfade mix:", e, file=sys.stderr)
        traceback.print_exc()
        return None


# ---------- App setup ----------
app = FastAPI(title="Music Intelligence API - corrected")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

BASE_DIR = Path(__file__).resolve().parent
UPLOAD_DIR = BASE_DIR / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)
CACHE_DIR = BASE_DIR / "cache_mfcc"
CACHE_DIR.mkdir(exist_ok=True)

ITUNES_SEARCH = "https://itunes.apple.com/search"

# Async download concurrency
MAX_CONCURRENT_DOWNLOADS = 6
semaphore = asyncio.Semaphore(MAX_CONCURRENT_DOWNLOADS)


def cache_path_for_url(url: str) -> Path:
    h = hashlib.sha1(url.encode("utf-8")).hexdigest()
    return CACHE_DIR / f"{h}.npy"


async def download_file_async(session: aiohttp.ClientSession, url: str, dst_path: str, timeout: int = 15) -> bool:
    try:
        async with semaphore:
            async with session.get(url, timeout=timeout) as resp:
                if resp.status != 200:
                    print(f"[download] status {resp.status} for {url}", file=sys.stderr)
                    return False
                with open(dst_path, "wb") as fd:
                    while True:
                        chunk = await resp.content.read(8192)
                        if not chunk:
                            break
                        fd.write(chunk)
                return True
    except Exception as e:
        print(f"[download] exception for {url}: {e}", file=sys.stderr)
        return False


async def get_or_compute_mfcc(session: aiohttp.ClientSession, preview_url: str, tmpdir: str):
    """
    For a given preview URL: try load cached MFCC (numpy .npy), otherwise
    download preview and compute MFCC using compute_mfcc_mean (blocking via thread).
    Returns numpy array MFCC mean or None on failure.
    """
    cpath = cache_path_for_url(preview_url)
    if cpath.exists():
        try:
            arr = np.load(str(cpath))
            return arr
        except Exception:
            try:
                cpath.unlink()
            except Exception:
                pass

    tmp_file = os.path.join(tmpdir, uuid.uuid4().hex + ".mp3")
    ok = await download_file_async(session, preview_url, tmp_file)
    if not ok:
        return None
    try:
        # compute_mfcc_mean is CPU-bound and likely blocking -> run in thread
        mfcc = await asyncio.to_thread(compute_mfcc_mean, tmp_file)
        if mfcc is None:
            return None
        arr = np.asarray(mfcc, dtype=float)
        try:
            np.save(str(cpath), arr)
        except Exception as e:
            print("[cache] failed to save mfcc cache:", e, file=sys.stderr)
        return arr
    except Exception as e:
        print("[mfcc] error computing mfcc for preview:", e, file=sys.stderr)
        traceback.print_exc()
        return None
    finally:
        try:
            os.remove(tmp_file)
        except Exception:
            pass


@app.post("/upload-analyze")
async def upload_analyze(file: UploadFile = File(...), candidate_limit: int = 8):
    """
    Analyze uploaded file and produce:
    - features (returned from analyze_file)
    - itunes_playlist (simple fallback)
    - similar_playlist (based on MFCC cosine similarity computed against iTunes preview clips)
    Default candidate_limit=8 for fast responses; increase if you want more thorough matching.
    """
    uid = uuid.uuid4().hex
    out_path = UPLOAD_DIR / f"{uid}_{file.filename}"
    with out_path.open("wb") as f:
        f.write(await file.read())
    print(f"[upload] saved {out_path}", file=sys.stderr)

    # analyze uploaded file
    try:
        features = analyze_file(str(out_path))
    except Exception as e:
        print("[analyze] error:", e, file=sys.stderr)
        traceback.print_exc()
        features = {}

    # determine query MFCC
    query_mfcc = None
    if features.get("mfcc_mean"):
        query_mfcc = np.asarray(features["mfcc_mean"], dtype=float)
    else:
        try:
            q = await asyncio.to_thread(compute_mfcc_mean, str(out_path))
            if q is not None:
                query_mfcc = np.asarray(q, dtype=float)
        except Exception as e:
            print("[mfcc] fallback compute error:", e, file=sys.stderr)

    # prepare search term (artist/title or filename)
    term = features.get("metadata", {}).get("artist") or features.get("metadata", {}).get("title") or Path(out_path).stem
    term = (term or "").strip()
    if not term:
        term = Path(out_path).stem

    # fallback itunes playlist (quick)
    itunes_playlist = []
    try:
        params = {"term": term, "media": "music", "limit": min(10, candidate_limit)}
        r = requests.get(ITUNES_SEARCH, params=params, timeout=8)
        if r.ok:
            for item in r.json().get("results", [])[:10]:
                itunes_playlist.append({
                    "trackName": item.get("trackName"),
                    "artistName": item.get("artistName"),
                    "previewUrl": item.get("previewUrl"),
                    "trackViewUrl": item.get("trackViewUrl"),
                    "artworkUrl100": item.get("artworkUrl100")
                })
    except Exception as e:
        print("[itunes] fallback error:", e, file=sys.stderr)

    similar_playlist = []
    # if we have candidate term and query mfcc, perform similarity search
    if term and query_mfcc is not None:
        try:
            # aggregate candidate results using tokenization to increase chance of preview hits
            search_terms = [term]
            stem = Path(out_path).stem
            tokens = []
            for sep in ("-", "_"):
                if sep in stem:
                    tokens = stem.split(sep)
                    break
            if not tokens:
                tokens = stem.split()
            good = [t for t in tokens if len(t) >= 3]
            if good:
                search_terms.extend(good)
                if len(good) >= 2:
                    search_terms.append(" ".join(good[:2]))
            # unique preserve order
            seen = set()
            search_terms = [s for s in search_terms if s and not (s in seen or seen.add(s))]

            candidates = []
            seen_ids = set()
            for st in search_terms:
                if not st:
                    continue
                try:
                    params = {"term": st, "media": "music", "limit": min(50, candidate_limit * 6)}
                    rr = requests.get(ITUNES_SEARCH, params=params, timeout=8)
                    if not rr.ok:
                        continue
                    items = rr.json().get("results", [])
                    for it in items:
                        # identify unique by trackId or (trackName|artistName)
                        tid = it.get("trackId") or (it.get("trackName", "") + "|" + it.get("artistName", ""))
                        if tid in seen_ids:
                            continue
                        preview = it.get("previewUrl")
                        if not preview:
                            continue
                        seen_ids.add(tid)
                        candidates.append(it)
                except Exception as e:
                    print("[itunes] term search error:", st, e, file=sys.stderr)

            # limit final candidates to candidate_limit
            candidates = candidates[:max(8, candidate_limit)]
            print(f"[itunes] candidates={len(candidates)}", file=sys.stderr)

            # compute MFCC for each candidate preview async and score
            scored = []
            async with aiohttp.ClientSession() as session:
                with tempfile.TemporaryDirectory() as td:
                    tasks = [ get_or_compute_mfcc(session, item.get("previewUrl"), td) for item in candidates ]
                    mfcc_results = await asyncio.gather(*tasks, return_exceptions=True)

                    for item, cand_mfcc in zip(candidates, mfcc_results):
                        if isinstance(cand_mfcc, Exception):
                            print("[mfcc task] exception:", cand_mfcc, file=sys.stderr)
                            continue
                        if cand_mfcc is None:
                            continue
                        try:
                            sim = float(cosine_similarity(query_mfcc, cand_mfcc))
                        except Exception as e:
                            print("[similarity] error:", e, file=sys.stderr)
                            sim = None
                        if sim is None:
                            continue
                        scored.append((sim, item))

            # sort and build playlist
            scored.sort(key=lambda x: x[0], reverse=True)
            for sim, item in scored[:10]:
                similar_playlist.append({
                    "trackName": item.get("trackName"),
                    "artistName": item.get("artistName"),
                    "previewUrl": item.get("previewUrl"),
                    "trackViewUrl": item.get("trackViewUrl"),
                    "artworkUrl100": item.get("artworkUrl100"),
                    "similarity": sim
                })
            print(f"[upload-analyze] similar_playlist_size={len(similar_playlist)}", file=sys.stderr)
        except Exception as e:
            print("[upload-analyze] similarity pass error:", e, file=sys.stderr)
            traceback.print_exc()

    return JSONResponse({
        "features": features,
        "itunes_playlist": itunes_playlist,
        "similar_playlist": similar_playlist
    })


@app.post("/search-artist")
async def search_artist(q: str = Form(...)):
    params = {"term": q, "media": "music", "limit": 10}
    try:
        r = requests.get(ITUNES_SEARCH, params=params, timeout=10)
        r.raise_for_status()
        items = r.json().get("results", [])
    except Exception as e:
        print("[search-artist] error:", e, file=sys.stderr)
        return {"results": []}
    results = []
    for item in items[:10]:
        results.append({
            "trackName": item.get("trackName"),
            "artistName": item.get("artistName"),
            "previewUrl": item.get("previewUrl"),
            "trackViewUrl": item.get("trackViewUrl"),
            "artworkUrl100": item.get("artworkUrl100")
        })
    return {"results": results}


@app.post("/dj-mix")
async def dj_mix(file1: UploadFile = File(...), file2: UploadFile = File(...)):
    """
    Tries dsp_generate_dj_mix (if available). If not present or fails,
    falls back to a quick crossfade using pydub.
    Returns audio file response on success, 500 with error JSON otherwise.
    """
    uid1 = uuid.uuid4().hex
    path1 = UPLOAD_DIR / f"{uid1}_{file1.filename}"
    with path1.open("wb") as f:
        f.write(await file1.read())

    uid2 = uuid.uuid4().hex
    path2 = UPLOAD_DIR / f"{uid2}_{file2.filename}"
    with path2.open("wb") as f:
        f.write(await file2.read())

    # try dsp_generate_dj_mix first
    try:
        if dsp_generate_dj_mix is not None:
            out = dsp_generate_dj_mix(str(path1), str(path2))
            if out and os.path.exists(out):
                return FileResponse(out, media_type="audio/mpeg", filename=os.path.basename(out))
            else:
                print("[dj-mix] dsp_generate_dj_mix returned no file, falling back", file=sys.stderr)
    except Exception as e:
        print("[dj-mix] dsp_generate_dj_mix exception:", e, file=sys.stderr)
        traceback.print_exc()

    # fallback crossfade
    out = generate_dj_mix_crossfade(str(path1), str(path2), out_dir=str(UPLOAD_DIR), crossfade_ms=7000)
    if out and os.path.exists(out):
        return FileResponse(out, media_type="audio/mpeg", filename=os.path.basename(out))
    return JSONResponse({"error": "mix failed"}, status_code=500)


@app.post("/moodboard")
async def moodboard(files: list[UploadFile] = File(...)):
    """
    Create a visual collage moodboard.
    Returns average_bpm and a 'collage' array where each item contains:
    - title, artist, artwork (artwork URL), dominant_color (#rrggbb), previewUrl
    """
    saved = []
    for file in files:
        uid = uuid.uuid4().hex
        path = UPLOAD_DIR / f"{uid}_{file.filename}"
        with path.open("wb") as f:
            f.write(await file.read())
        saved.append(str(path))

    combined = {"average_bpm": None, "collage": []}
    bpms = []
    artist_term = None

    for s in saved:
        try:
            r = analyze_file(s)
            if r.get("tempo"):
                bpms.append(r["tempo"])
            if not artist_term:
                artist_term = r.get("metadata", {}).get("artist")
        except Exception as e:
            print("[moodboard] analyze error:", s, e, file=sys.stderr)

    if bpms:
        combined["average_bpm"] = sum(bpms) / len(bpms)

    # fallback search term from filename tokens
    if not artist_term and saved:
        stem = Path(saved[0]).stem
        tokens = []
        for sep in ("-", "_"):
            if sep in stem:
                tokens = stem.split(sep)
                break
        if not tokens:
            tokens = stem.split()
        good = [t for t in tokens if len(t) >= 3]
        artist_term = " ".join(good[:2]) if good else stem

    collage = []
    try:
        if artist_term:
            params = {"term": artist_term, "media": "music", "limit": 20}
            r = requests.get(ITUNES_SEARCH, params=params, timeout=10)
            if r.ok:
                items = r.json().get("results", [])[:20]
                for item in items:
                    art = item.get("artworkUrl100") or item.get("artworkUrl60")
                    if not art:
                        continue
                    dominant_hex = None
                    try:
                        resp = requests.get(art, timeout=8)
                        if resp.ok:
                            img = Image.open(BytesIO(resp.content)).convert("RGBA")
                            img_small = img.resize((64, 64))
                            colors = img_small.getcolors(64 * 64)
                            if colors:
                                colors_filtered = [(cnt, col) for cnt, col in colors if col[3] > 0]
                                if colors_filtered:
                                    colors_filtered.sort(reverse=True, key=lambda x: x[0])
                                    r_c, g_c, b_c, a_c = colors_filtered[0][1]
                                    dominant_hex = "#{:02x}{:02x}{:02x}".format(r_c, g_c, b_c)
                    except Exception as e:
                        print("[moodboard] artwork fetch/color error:", art, e, file=sys.stderr)
                    collage.append({
                        "title": item.get("trackName"),
                        "artist": item.get("artistName"),
                        "artwork": art,
                        "dominant_color": dominant_hex,
                        "previewUrl": item.get("previewUrl")
                    })
    except Exception as e:
        print("[moodboard] itunes search error:", e, file=sys.stderr)

    combined["collage"] = collage
    return combined


@app.post("/ping")
async def ping():
    return {"ok": True}


if __name__ == "__main__":
    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, reload=True)
