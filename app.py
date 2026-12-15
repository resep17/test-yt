"""Uji coba: apakah server Vercel diblokir YouTube?

Login YouTube (opsional): isi env YT_COOKIES dengan isi file cookies.txt, atau YT_COOKIES_B64
dengan versi base64-nya. Lihat README.

Endpoint:
  GET /api/health                -> info lingkungan (versi Python, yt-dlp, runtime JS, cookies)
  GET  /api/test?url=<youtube>   -> 3 langkah uji (cookies dari env, jika ada)
  POST /api/test {url, cookies}  -> sama, memakai cookies yang ditempel di halaman (tidak disimpan)
  Langkah uji:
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
import tempfile
import time
import urllib.request

import yt_dlp
from fastapi import FastAPI, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

app = FastAPI(title="Vercel × YouTube block test")

DEFAULT_URL = "https://www.youtube.com/watch?v=jNQXAC9IVRw"  # "Me at the zoo", 19 detik
PROBE_BYTES = 512 * 1024


TMP = "/tmp" if os.name != "nt" else os.path.join(os.environ.get("TEMP", "."), "vercel-yt-test")
DENO_TMP = os.path.join(TMP, "deno" + (".exe" if os.name == "nt" else ""))
COOKIES_TMP = os.path.join(TMP, "cookies.txt")
_js_cache: dict = {}


def _make_executable(path: str) -> str:
    """Folder deploy Vercel bisa read-only / tanpa izin eksekusi: salin ke /tmp bila perlu."""
    if os.access(path, os.X_OK):
        return path
    os.makedirs(TMP, exist_ok=True)
    if not os.path.exists(DENO_TMP):
        shutil.copy(path, DENO_TMP)
    os.chmod(DENO_TMP, os.stat(DENO_TMP).st_mode | stat.S_IEXEC)
    return DENO_TMP


def _deno_candidates() -> list[str]:
    exe = "deno.exe" if os.name == "nt" else "deno"
    found: list[str] = []
    try:
        from deno import find_deno_bin

        found.append(find_deno_bin())
    except Exception:  # noqa: BLE001
        pass
    # Lokasi lain tempat pip/uv bisa menaruh binary: bin/ di samping site-packages, atau *.data/scripts.
    for base in sys.path:
        if not base or not os.path.isdir(base):
            continue
        found.append(os.path.join(base, "bin", exe))
        found.append(os.path.join(os.path.dirname(base), "bin", exe))
        for name in os.listdir(base):
            if name.startswith("deno-") and name.endswith(".data"):
                found.append(os.path.join(base, name, "scripts", exe))
    if shutil.which("deno"):
        found.append(shutil.which("deno"))
    return [p for p in found if p and os.path.isfile(p)]


def _download_deno() -> str | None:
    """Cadangan terakhir di Linux: unduh Deno resmi dari GitHub ke /tmp (sekali per instance)."""
    if os.name == "nt" or os.getenv("DENO_AUTO_DOWNLOAD", "1") != "1":
        return None
    if os.path.isfile(DENO_TMP):
        return DENO_TMP
    try:
        from importlib.metadata import version

        ver = version("deno")
    except Exception:  # noqa: BLE001
        ver = "2.6.4"
    url = f"https://github.com/denoland/deno/releases/download/v{ver}/deno-x86_64-unknown-linux-gnu.zip"
    import io
    import zipfile

    os.makedirs(TMP, exist_ok=True)
    with urllib.request.urlopen(url, timeout=60) as resp:
        with zipfile.ZipFile(io.BytesIO(resp.read())) as zf:
            with zf.open("deno") as src, open(DENO_TMP, "wb") as dst:
                shutil.copyfileobj(src, dst)
    os.chmod(DENO_TMP, 0o755)
    return DENO_TMP


def _js_runtime() -> tuple[str, str] | None:
    """Cari runtime JavaScript untuk yt-dlp. Hasil disimpan supaya pencarian hanya sekali per instance."""
    if "value" in _js_cache:
        return _js_cache["value"]
    value: tuple[str, str] | None = None
    candidates = _deno_candidates()
    if candidates:
        value = ("deno", _make_executable(candidates[0]))
    else:
        try:
            path = _download_deno()
            if path:
                value = ("deno", path)
        except Exception as exc:  # noqa: BLE001
            _js_cache["error"] = f"Gagal mengunduh Deno: {exc}"
    if value is None and shutil.which("node"):
        value = ("node", shutil.which("node"))
    _js_cache["value"] = value
    return value


def _cookie_file() -> str | None:
    """Cookies login YouTube dari env YT_COOKIES (isi cookies.txt) atau YT_COOKIES_B64 (base64).

    Ditulis ke /tmp karena yt-dlp juga menyimpan cookies yang diperbarui ke file yang sama.
    """
    raw = os.getenv("YT_COOKIES", "")
    b64 = os.getenv("YT_COOKIES_B64", "")
    if b64 and not raw:
        import base64

        raw = base64.b64decode(b64).decode("utf-8", "replace")
    if not raw.strip():
        return None
    if not os.path.isfile(COOKIES_TMP):
        os.makedirs(TMP, exist_ok=True)
        with open(COOKIES_TMP, "w", encoding="utf-8") as fh:
            fh.write(_normalize_cookies(raw))
    return COOKIES_TMP


def _from_devtools(text: str) -> str | None:
    """Ubah tabel cookie salinan Chrome DevTools (Name, Value, Domain, Path, Expires, Size, HttpOnly,
    Secure, ...) ke baris Netscape cookies.txt. Mengembalikan None jika bukan format itu."""
    import re
    from datetime import datetime

    out = []
    for line in text.splitlines():
        p = line.split("\t")
        if not (len(p) >= 5 and p[1].upper() not in ("TRUE", "FALSE") and "." in p[2]
                and p[3].startswith("/") and (re.match(r"\d{4}-\d{2}-\d{2}T", p[4]) or p[4].lower() == "session")):
            continue
        name, value, domain, path, expires = (x.strip() for x in p[:5])
        http_only = len(p) > 6 and p[6].strip() == "✓"
        secure = (len(p) > 7 and p[7].strip() == "✓") or name.startswith(("__Secure-", "__Host-"))
        try:
            exp = 0 if expires.lower() == "session" else int(
                datetime.fromisoformat(expires.replace("Z", "+00:00")).timestamp())
        except ValueError:
            exp = 0
        out.append("\t".join([
            ("#HttpOnly_" if http_only else "") + domain,
            "TRUE" if domain.startswith(".") else "FALSE",
            path,
            "TRUE" if secure else "FALSE",
            str(exp),
            name,
            value,
        ]))
    return "\n".join(out) if out else None


def _normalize_cookies(raw: str) -> str:
    """Rapikan teks cookies.txt: CRLF Windows, "\n" literal (dari env Vercel), tabel DevTools, header Netscape."""
    text = raw.replace("\r\n", "\n")
    if "\n" not in text.strip() and "\\n" in text:
        text = text.replace("\\n", "\n").replace("\\t", "\t")
    text = (_from_devtools(text) or text).strip() + "\n"
    if not text.startswith("# Netscape"):
        text = "# Netscape HTTP Cookie File\n" + text
    return text


def _cookie_summary() -> dict:
    """Ringkasan cookies tanpa membuka isinya."""
    path = _cookie_file()
    if not path:
        return {"loaded": False}
    # Baris "#HttpOnly_..." adalah cookie, bukan komentar.
    lines = [ln for ln in open(path, encoding="utf-8")
             if ln.strip() and (not ln.startswith("#") or ln.startswith("#HttpOnly_"))]
    names = {ln.split("\t")[5] for ln in lines if ln.count("\t") >= 6}
    return {
        "loaded": True,
        "count": len(lines),
        "has_login": bool(names & {"SAPISID", "__Secure-3PAPISID", "LOGIN_INFO"}),
    }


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
        "js_runtime_error": _js_cache.get("error"),
        "cookies": _cookie_summary(),
        "on_vercel": bool(os.getenv("VERCEL")),
        "region": os.getenv("VERCEL_REGION"),
    }


class TestRequest(BaseModel):
    url: str = Field(DEFAULT_URL, max_length=300)
    # Isi cookies.txt (format Netscape). Hanya dipakai untuk request ini, tidak disimpan di server.
    cookies: str | None = Field(None, max_length=200_000)


@app.get("/api/test")
def test_get(url: str = Query(DEFAULT_URL, max_length=300)):
    """Uji memakai cookies dari environment variable (jika ada)."""
    return _run_test(url, _cookie_file(), "env")


@app.post("/api/test")
def test_post(body: TestRequest):
    """Uji memakai cookies yang ditempel di halaman. File sementara dihapus setelah selesai."""
    if not (body.cookies and body.cookies.strip()):
        return _run_test(body.url, _cookie_file(), "env")
    os.makedirs(TMP, exist_ok=True)
    fd, path = tempfile.mkstemp(prefix="cookies-", suffix=".txt", dir=TMP)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(_normalize_cookies(body.cookies))
        return _run_test(body.url, path, "request")
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def _run_test(url: str, cookies: str | None, cookie_source: str) -> dict:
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
    if cookies:
        opts["cookiefile"] = cookies

    result: dict = {
        "url": url,
        "region": os.getenv("VERCEL_REGION"),
        "js_runtime": js[0] if js else None,
        "cookies": bool(cookies),
        "cookie_source": cookie_source if cookies else None,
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
    if any("cookies are no longer valid" in ln for ln in log.lines):
        result["cookie_warning"] = "Cookies sudah tidak valid (dirotasi YouTube). Ekspor ulang dari jendela private."
    result["log"] = log.lines[-15:]
    result["seconds"] = round(time.time() - started, 2)
    return result


# Halaman uji. Di Vercel, file di public/ juga disajikan langsung oleh CDN.
@app.get("/", include_in_schema=False)
def index():
    return FileResponse(os.path.join(os.path.dirname(os.path.abspath(__file__)), "public", "index.html"))
