"""Uji coba: apakah server Vercel diblokir YouTube?

Endpoint:
  GET /api/health                -> info lingkungan (versi Python, yt-dlp, runtime JS)
  GET /api/test?url=<youtube>    -> 3 langkah uji:
      1. ambil info video (judul, durasi)
      2. ambil daftar format audio/video
      3. unduh 512 KB pertama audio, untuk memastikan file benar-benar bisa diambil
"""

from __future__ import annotations

import os
import platform
import shutil
import stat
import sys
import time
import urllib.request

import yt_dlp
from fastapi import FastAPI, Query
from fastapi.responses import FileResponse

app = FastAPI(title="Vercel × YouTube block test")

DEFAULT_URL = "https://www.youtube.com/watch?v=jNQXAC9IVRw"  # "Me at the zoo", 19 detik
PROBE_BYTES = 512 * 1024


def _js_runtime() -> tuple[str, str] | None:
    """Cari runtime JavaScript untuk yt-dlp: deno (dari paket pip) atau node/deno di PATH."""
    try:
        from deno import find_deno_bin

        path = find_deno_bin()
        if path and os.path.exists(path):
            if not os.access(path, os.X_OK):
                # Folder deploy bisa read-only / tanpa izin eksekusi: salin ke /tmp.
                tmp = "/tmp/deno"
                if not os.path.exists(tmp):
                    shutil.copy(path, tmp)
                    os.chmod(tmp, os.stat(tmp).st_mode | stat.S_IEXEC)
                path = tmp
            return "deno", path
    except Exception:  # noqa: BLE001
        pass
    for name in ("deno", "node"):
        path = shutil.which(name)
        if path:
            return name, path
    return None


class _Log:
    """Kumpulkan pesan yt-dlp supaya bisa ditampilkan di hasil uji."""

    def __init__(self) -> None:
        self.lines: list[str] = []

    def debug(self, msg: str) -> None:
        pass

    def info(self, msg: str) -> None:
        pass

    def warning(self, msg: str) -> None:
        self.lines.append(f"WARNING: {msg}")

    def error(self, msg: str) -> None:
        self.lines.append(f"ERROR: {msg}")


def _diagnose(text: str) -> str:
    low = text.lower()
    if "not a bot" in low or "sign in to confirm" in low:
        return "DIBLOKIR: YouTube meminta login untuk membuktikan bukan bot (IP server ditandai)."
    if "http error 403" in low or "403: forbidden" in low:
        return "DIBLOKIR: YouTube menolak unduhan (HTTP 403)."
    if "http error 429" in low or "too many requests" in low:
        return "DIBATASI: terlalu banyak permintaan dari IP ini (HTTP 429)."
    if "requested format is not available" in low or "only images are available" in low:
        return "GAGAL: tidak ada format yang bisa diunduh (biasanya runtime JS tidak jalan atau IP dibatasi)."
    if "video unavailable" in low:
        return "Video tidak tersedia (bukan masalah blokir, coba video lain)."
    return "GAGAL: lihat pesan error untuk detail."


@app.get("/api/health")
def health():
    js = _js_runtime()
    return {
        "ok": True,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "yt_dlp": yt_dlp.version.__version__,
        "js_runtime": {"name": js[0], "path": js[1]} if js else None,
        "on_vercel": bool(os.getenv("VERCEL")),
        "region": os.getenv("VERCEL_REGION"),
    }


@app.get("/api/test")
def test(url: str = Query(DEFAULT_URL, max_length=300)):
    started = time.time()
    log = _Log()
    js = _js_runtime()
    opts = {
        "quiet": True,
        "no_warnings": False,
        "noplaylist": True,
        "logger": log,
        "cachedir": "/tmp/yt-dlp-cache",
        "ignore_no_formats_error": True,
    }
    if js:
        opts["js_runtimes"] = {js[0]: {"path": js[1]}}

    result: dict = {
        "url": url,
        "region": os.getenv("VERCEL_REGION"),
        "js_runtime": js[0] if js else None,
        "steps": {},
    }

    # Langkah 1 & 2: info + daftar format
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as exc:  # noqa: BLE001
        msg = str(exc)
        result["steps"]["info"] = {"ok": False, "error": msg[-800:]}
        result["verdict"] = _diagnose(msg)
        result["blocked"] = result["verdict"].startswith(("DIBLOKIR", "DIBATASI"))
        result["log"] = log.lines[-15:]
        result["seconds"] = round(time.time() - started, 2)
        return result

    formats = info.get("formats") or []
    audio = [f for f in formats if f.get("vcodec") == "none" and f.get("acodec") not in (None, "none") and f.get("url")]
    video = [f for f in formats if f.get("vcodec") not in (None, "none") and f.get("url")]
    result["steps"]["info"] = {
        "ok": True,
        "title": info.get("title"),
        "channel": info.get("channel"),
        "duration": info.get("duration"),
    }
    result["steps"]["formats"] = {
        "ok": bool(audio),
        "audio": len(audio),
        "video": len(video),
        "max_height": max((f.get("height") or 0 for f in video), default=0),
    }

    # Langkah 3: unduh potongan awal audio terbaik
    if audio:
        best = max(audio, key=lambda f: f.get("abr") or 0)
        headers = dict(best.get("http_headers") or {})
        headers["Range"] = f"bytes=0-{PROBE_BYTES - 1}"
        t = time.time()
        try:
            req = urllib.request.Request(best["url"], headers=headers)
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = resp.read(PROBE_BYTES)
                result["steps"]["download"] = {
                    "ok": len(data) > 0,
                    "status": resp.status,
                    "bytes": len(data),
                    "format": f"{best.get('format_id')} {best.get('ext')} {best.get('abr')}kbps",
                    "kbps": round(len(data) * 8 / 1000 / max(time.time() - t, 0.001)),
                }
        except Exception as exc:  # noqa: BLE001
            result["steps"]["download"] = {"ok": False, "error": str(exc)[-400:]}
    else:
        result["steps"]["download"] = {"ok": False, "error": "Tidak ada format audio yang bisa dicoba."}

    all_ok = all(step.get("ok") for step in result["steps"].values())
    if all_ok:
        result["verdict"] = "LOLOS: server ini bisa mengambil info dan mengunduh audio dari YouTube."
        result["blocked"] = False
    else:
        joined = " ".join(str(s.get("error", "")) for s in result["steps"].values()) + " ".join(log.lines)
        result["verdict"] = _diagnose(joined)
        result["blocked"] = result["verdict"].startswith(("DIBLOKIR", "DIBATASI"))
    result["log"] = log.lines[-15:]
    result["seconds"] = round(time.time() - started, 2)
    return result


# Halaman uji. Di Vercel, file di public/ juga disajikan langsung oleh CDN.
@app.get("/", include_in_schema=False)
def index():
    return FileResponse(os.path.join(os.path.dirname(os.path.abspath(__file__)), "public", "index.html"))
