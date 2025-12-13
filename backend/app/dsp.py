# backend/app/dsp.py
import sys
import os

def analyze_file(path):
    """
    Provide metadata, tempo and MFCC mean vector (or fallback).
    Uses librosa if available; otherwise returns safe defaults.
    """
    meta = {"filename": os.path.basename(path)}
    try:
        import librosa
        import numpy as np
        import mutagen
        # load up to 60 seconds (faster)
        y, sr = librosa.load(path, sr=22050, mono=True, duration=60)
        # tempo
        try:
            tempo, beats = librosa.beat.beat_track(y=y, sr=sr)
        except Exception:
            tempo, beats = None, []
        # MFCC mean (n_mfcc=20)
        mfcc = librosa.feature.mfcc(y=y, sr=sr, n_mfcc=20)
        mfcc_mean = np.mean(mfcc, axis=1).tolist()
        # chroma
        chroma = librosa.feature.chroma_cqt(y=y, sr=sr).mean(axis=1).tolist()
        # basic tags
        tags = {}
        try:
            audio = mutagen.File(path, easy=True)
            if audio:
                tags["title"] = audio.get("title", [None])[0]
                tags["artist"] = audio.get("artist", [None])[0]
        except Exception:
            pass

        return {
            "tempo": float(tempo) if tempo else None,
            "beats_count": int(len(beats)) if beats is not None else None,
            "mfcc_mean": mfcc_mean,
            "chroma_mean": chroma,
            "metadata": tags
        }
    except Exception as e:
        # fallback
        return {"tempo": None, "beats_count": None, "mfcc_mean": None, "chroma_mean": None, "metadata": {}, "error": str(e)}

def compute_mfcc_mean(path, n_mfcc=20, duration=45):
    try:
        import librosa
        import numpy as np
        y, sr = librosa.load(path, sr=22050, mono=True, duration=duration)
        mfcc = librosa.feature.mfcc(y=y, sr=sr, n_mfcc=n_mfcc)
        return np.mean(mfcc, axis=1)
    except Exception:
        return None

def cosine_similarity(vec_a, vec_b):
    try:
        import numpy as np
        if vec_a is None or vec_b is None:
            return None
        a = np.asarray(vec_a, dtype=float)
        b = np.asarray(vec_b, dtype=float)
        if a.shape != b.shape:
            minlen = min(a.shape[0], b.shape[0])
            a = a[:minlen]
            b = b[:minlen]
        denom = (np.linalg.norm(a) * np.linalg.norm(b))
        if denom == 0:
            return None
        return float(np.dot(a, b) / denom)
    except Exception:
        return None

def generate_dj_mix(path_a: str, path_b: str, out_dir: str = None, crossfade_ms: int = 8000, target_duration: int = None):
    """
    Create a simple DJ mix from two input audio files.
    Steps:
      - estimate tempos for both files (librosa)
      - time-stretch file B to match tempo A (if detected)
      - create a crossfade overlay using pydub
      - export result as MP3 and return output path (string) or None on failure

    Args:
      path_a, path_b: input file paths
      out_dir: directory to place output (defaults to same folder as path_a)
      crossfade_ms: length of crossfade in milliseconds
      target_duration: optional maximum output duration in seconds (None = keep natural)

    Returns:
      path to generated MP3 (str) or None
    """
    try:
        import librosa
        import soundfile as sf
        from pydub import AudioSegment
        import numpy as np
        import tempfile
        import os
        import uuid
    except Exception as e:
        print("generate_dj_mix missing dependency:", e, file=sys.stderr)
        return None

    try:
        # estimate tempos using librosa (load short durations for speed)
        y1, sr1 = librosa.load(path_a, sr=22050, mono=True, duration=60)
        y2, sr2 = librosa.load(path_b, sr=22050, mono=True, duration=60)

        try:
            tempo1, _ = librosa.beat.beat_track(y=y1, sr=sr1)
        except Exception:
            tempo1 = None
        try:
            tempo2, _ = librosa.beat.beat_track(y=y2, sr=sr2)
        except Exception:
            tempo2 = None

        # If tempo found for both, time-stretch track B to match A
        tmp_b_path = None
        if tempo1 and tempo2 and tempo2 > 0:
            rate = float(tempo1) / float(tempo2)
            if rate <= 0:
                rate = 1.0
            # use librosa to time-stretch the entire file (may be slow for long tracks)
            try:
                full_y2, full_sr2 = librosa.load(path_b, sr=22050, mono=True)
                stretched = librosa.effects.time_stretch(full_y2, rate)
                # write stretched to temp file (wav)
                fd, tmp_b_path = tempfile.mkstemp(suffix=".wav")
                os.close(fd)
                sf.write(tmp_b_path, stretched, 22050, subtype='PCM_16')
            except Exception as e:
                print("time-stretch failed, falling back to original:", e, file=sys.stderr)
                tmp_b_path = None

        # define final audio segments using pydub
        try:
            if tmp_b_path:
                seg_b = AudioSegment.from_file(tmp_b_path)
            else:
                seg_b = AudioSegment.from_file(path_b)
            seg_a = AudioSegment.from_file(path_a)
        except Exception as e:
            print("pydub load error:", e, file=sys.stderr)
            # cleanup
            if tmp_b_path and os.path.exists(tmp_b_path):
                os.remove(tmp_b_path)
            return None

        # Optionally trim to target_duration (in seconds) if provided
        if target_duration:
            ms = int(target_duration * 1000)
            if len(seg_a) > ms:
                seg_a = seg_a[:ms]
            if len(seg_b) > ms:
                seg_b = seg_b[:ms]

        # Simple mixing strategy:
        # - Play seg_a from start
        # - Start seg_b so that it crossfades into seg_a's end (or overlay midway)
        # - We will overlay seg_b starting at (len(seg_a) - crossfade_ms) so seg_b fades in while seg_a fades out
        len_a = len(seg_a)
        len_b = len(seg_b)

        # If seg_b is shorter than crossfade, reduce crossfade
        cf_ms = min(crossfade_ms, len_a // 2, len_b // 2)

        # Point at which to start seg_b relative to seg_a (ms)
        start_b = max(0, len_a - cf_ms)

        # Create silent canvas long enough to hold the final mix
        out_length = max(len_a, start_b + len_b)
        canvas = AudioSegment.silent(duration=out_length)

        # place seg_a at 0
        canvas = canvas.overlay(seg_a, position=0)

        # overlay seg_b at start_b with a crossfade handled by applying fades
        # apply fade out to seg_a end and fade in to seg_b start for smoother transition
        seg_a_faded = seg_a.fade_out(cf_ms)
        seg_b_faded = seg_b.fade_in(cf_ms)

        # overlay faded versions
        canvas = AudioSegment.silent(duration=out_length)
        canvas = canvas.overlay(seg_a_faded, position=0)
        canvas = canvas.overlay(seg_b_faded, position=start_b)

        # Export final mix to mp3 in out_dir
        if out_dir is None:
            out_dir = os.path.dirname(path_a) or "."
        os.makedirs(out_dir, exist_ok=True)
        out_name = f"mix_{uuid.uuid4().hex[:8]}.mp3"
        out_path = os.path.join(out_dir, out_name)

        # export uses ffmpeg; ensure ffmpeg is installed and on PATH
        canvas.export(out_path, format="mp3", bitrate="192k")
        print(f"[generate_dj_mix] exported mix to {out_path}", file=sys.stderr)

        # cleanup temp stretched file
        if tmp_b_path and os.path.exists(tmp_b_path):
            os.remove(tmp_b_path)

        return out_path
    except Exception as e:
        print("generate_dj_mix exception:", e, file=sys.stderr)
        traceback.print_exc()
        return None

