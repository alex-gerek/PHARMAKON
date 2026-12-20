import os
import sys
import json
import shutil
import asyncio
import secrets
import subprocess
import urllib.parse
from pathlib import Path

# Setup paths for standard and frozen environments
if getattr(sys, 'frozen', False):
    BASE_DIR = Path(getattr(sys, '_MEIPASS', Path(sys.executable).resolve().parent))
    PROJECT_DIR = Path(sys.executable).resolve().parent
    SCRIPT_DIR = BASE_DIR / "gui" if (BASE_DIR / "gui").exists() else BASE_DIR
    sys.path.insert(0, str(PROJECT_DIR))
    sys.path.insert(0, str(BASE_DIR))
else:
    SCRIPT_DIR = Path(__file__).resolve().parent
    PROJECT_DIR = SCRIPT_DIR.parent
    sys.path.insert(0, str(PROJECT_DIR))

try:
    import auto_updater
    auto_updater.activate_live_patches(load_server=False)
except Exception:
    auto_updater = None

import remaster_engine
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
import uvicorn

# Cryptographic Session Token & Security Policy
SESSION_TOKEN = os.environ.get("PHARMAKON_SESSION_TOKEN") or secrets.token_hex(32)
TOKEN_FILE = PROJECT_DIR / ".session_token"
try:
    # Tests import this module too: they must not overwrite the token of a running console
    if "pytest" in sys.modules:
        raise RuntimeError("test run: token file left alone")
    TOKEN_FILE.write_text(SESSION_TOKEN, encoding="utf-8")
    if sys.platform != "win32":
        os.chmod(TOKEN_FILE, 0o600)
except Exception:
    pass

ALLOWED_HOSTS = {
    "127.0.0.1:7860", "localhost:7860", "127.0.0.1", "localhost", "testserver"
}
ALLOWED_ORIGINS = {
    "http://127.0.0.1:7860", "http://localhost:7860", "http://testserver"
}
ALLOWED_AUDIO_EXTENSIONS = {".wav", ".mp3", ".flac", ".ogg", ".aiff", ".aif"}
ALLOWED_UPLOAD_EXTS = {".wav", ".mp3", ".flac", ".ogg", ".zip", ".aiff", ".aif"}
MAX_UPLOAD_SIZE = 250 * 1024 * 1024  # 250 MB

app = FastAPI(title="PHARMAKON 3.3 Studio Console", version="3.3.3")

# Strict CORS: Only local loopback origins
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:7860", "http://localhost:7860", "http://testserver"],
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


@app.middleware("http")
async def security_hardening_middleware(request: Request, call_next):
    # 1. Host header validation
    host = request.headers.get("Host", "").strip()
    if host and host not in ALLOWED_HOSTS:
        return JSONResponse(status_code=403, content={"detail": "Forbidden: invalid Host header"})

    # 2. Sec-Fetch-Site CSRF defense
    sec_fetch_site = request.headers.get("Sec-Fetch-Site", "").lower()
    if sec_fetch_site == "cross-site":
        return JSONResponse(status_code=403, content={"detail": "Forbidden: cross-site requests blocked"})

    # 3. Origin header validation
    origin = request.headers.get("Origin")
    if origin and origin not in ALLOWED_ORIGINS:
        return JSONResponse(status_code=403, content={"detail": "Forbidden: untrusted Origin"})

    # 4. Session Token authentication for /api/* endpoints
    path = request.url.path
    if path.startswith("/api/"):
        # Exempt public bootstrap & launcher probes
        # (/api/shutdown is not exempt: the launcher reads the token from .session_token)
        exempt_paths = {"/api/session-token", "/api/system-info", "/api/demos"}
        if path not in exempt_paths:
            # Header or cookie only: a token in the URL ends up in logs and browser history
            req_token = (
                request.headers.get("X-Session-Token")
                or request.cookies.get("pharmakon_session_token")
                or ""
            )
            if not req_token and _is_legacy_launcher_stop(request):
                pass
            elif not req_token or not secrets.compare_digest(req_token.encode("utf-8"), SESSION_TOKEN.encode("utf-8")):
                return JSONResponse(
                    status_code=401,
                    content={"detail": "Unauthorized: invalid or missing session token"}
                )

    response = await call_next(request)
    return response


def _is_legacy_launcher_stop(request: Request) -> bool:
    """Stop from a 3.x launcher frozen before 3.3.3 (Pharmakon.exe --stop, Stop_Pharmakon.bat).

    Those launchers POST /api/shutdown without a token, and a live patch updates this file
    but not the exe, so they would no longer stop the console. Allowed only for a bare
    Python urllib client: a browser page always sends Origin (and Sec-Fetch-*) on a POST,
    so no web page can use this path. Loopback Host is already enforced above."""
    if request.method != "POST" or request.url.path != "/api/shutdown":
        return False
    h = request.headers
    if h.get("Origin") or h.get("Referer") or h.get("Sec-Fetch-Site") or h.get("Sec-Fetch-Mode"):
        return False
    return h.get("User-Agent", "").startswith("Python-urllib/")


UPLOAD_DIR = PROJECT_DIR / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)

# PyInstaller >= 6 puts bundled data in _internal (sys._MEIPASS), not next to the exe:
# look there first, then beside the exe / project root.
_DEMO_CANDIDATES = [Path(getattr(sys, "_MEIPASS", PROJECT_DIR)) / "demo_audio", PROJECT_DIR / "demo_audio"]
DEMO_DIR = next((d for d in _DEMO_CANDIDATES if d.exists()), _DEMO_CANDIDATES[-1])

DEMO_TRACKS = [
    {
        "id": "bronze_psalter",
        "title": "Bronze Psalter (Single WAV)",
        "subtitle": "AI De-Harshing & Tape Saturation",
        "path": str(DEMO_DIR / "bronze_psalter" / "Bronze_Psalter_Demo.wav"),
        "rel_path": "demo_audio/bronze_psalter/Bronze_Psalter_Demo.wav",
        "type": "file"
    },
    {
        "id": "gravity_stems",
        "title": "GRAVITY HAS AN ADDRESS (4 Stems)",
        "subtitle": "Stem Mastering & Sub Crossover",
        "path": str(DEMO_DIR / "gravity_stems"),
        "rel_path": "demo_audio/gravity_stems",
        "type": "stems"
    }
]


@app.get("/api/session-token")
def get_session_token(request: Request):
    """Provides session token to local loopback UI during initialization."""
    client_host = request.client.host if request.client else ""
    if client_host and client_host not in ("127.0.0.1", "localhost", "::1", "testclient"):
        raise HTTPException(status_code=403, detail="Forbidden")
    return {"token": SESSION_TOKEN}


@app.get("/api/demos")
def get_demos():
    return {"demos": DEMO_TRACKS}


def _nd():
    """macOS/Linux dialogs and open/reveal (imported lazily: Windows never needs it)."""
    try:
        from gui import native_dialogs
    except ImportError:
        import native_dialogs
    return native_dialogs


def _default_dir(*names):
    for n in names:
        d = os.path.expanduser(n)
        if os.path.isdir(d):
            return d
    return os.path.expanduser("~")


@app.post("/api/browse-native")
def browse_native(mode: str = "file"):
    """Opens the native file/folder picker (Windows: tkinter, macOS: system dialog)."""
    if sys.platform == "darwin":
        title = "PHARMAKON // Select Stems Folder" if mode == "folder" else "PHARMAKON // Select Audio File"
        selected = _nd().mac_choose(mode, title, _default_dir("~/Music"))
        if selected:
            return {"success": True, "selected_path": os.path.normpath(selected)}
        return {"success": False, "cancelled": True}
    if sys.platform.startswith("linux"):
        try:
            import tkinter  # noqa: F401  (python3-tk is optional on Linux)
        except ImportError:
            title = "PHARMAKON // Select Stems Folder" if mode == "folder" else "PHARMAKON // Select Audio File"
            selected = _nd().linux_zenity_choose(mode, title, _default_dir("~/Music"))
            if selected:
                return {"success": True, "selected_path": os.path.normpath(selected)}
            return {"success": False, "error": "No file dialog available: install python3-tk or zenity, or paste the path"}
    try:
        import tkinter as tk
        import tkinter.filedialog as fd
        root = tk.Tk()
        root.withdraw()
        root.attributes('-topmost', True)

        music_dir = Path.home() / "Music"
        init_dir = str(music_dir) if music_dir.exists() else str(Path.home())

        if mode == "folder":
            selected = fd.askdirectory(title="PHARMAKON // Select Stems Folder", initialdir=init_dir)
        else:
            selected = fd.askopenfilename(
                title="PHARMAKON // Select Audio File",
                initialdir=init_dir,
                filetypes=[
                    ("Audio Files (*.wav, *.mp3, *.flac, *.ogg)", "*.wav;*.mp3;*.flac;*.ogg;*.aiff;*.aif"),
                    ("All Files (*.*)", "*.*")
                ]
            )
        root.destroy()
        if selected:
            selected = os.path.normpath(selected)
            return {"success": True, "selected_path": selected}
        return {"success": False, "selected_path": ""}
    except Exception as e:
        return {"success": False, "error": str(e), "selected_path": ""}


@app.get("/api/system-info")
def get_system_info():
    demos = [d for d in DEMO_TRACKS if os.path.exists(d["path"])]
    ver = "3.3.3"
    if auto_updater is not None:
        try:
            ver = auto_updater.get_active_version_info().get("version", ver)
        except Exception:
            pass
    return {
        "engine": "PHARMAKON 3.3 PRO DSP (Clean Chain)",
        "version": ver,
        "auto_update": True,
        "author": "Lex Gerek",
        "default_params": remaster_engine.DEFAULT_PARAMS,
        "presets": remaster_engine.PRESETS,
        "demos": demos,
        "status": "ready"
    }


def _legacy_updater() -> bool:
    """True when this server.py was live-patched onto an older frozen auto_updater (3.0.x)
    that has no signed-update API. Those clients still sync patches at startup; the
    manual check must not crash with a 500."""
    return auto_updater is not None and not hasattr(auto_updater, "check_online_updates")


def _check_online(timeout: float) -> dict:
    if _legacy_updater():
        st = dict(auto_updater.get_cached_status())
        st.setdefault("signature_verified", False)
        st["legacy_updater"] = True
        return st
    return auto_updater.check_online_updates(timeout)


@app.get("/api/update-status")
async def get_update_status():
    if auto_updater is None:
        return {"state": "offline", "local_version": "3.3.3", "signature_verified": False}
    cached = auto_updater.get_cached_status()
    if cached.get("state") == "idle":
        return await asyncio.to_thread(_check_online, 2.5)
    return cached


@app.post("/api/check-update")
async def check_update():
    """Checks for signed release updates without silent modification."""
    if auto_updater is None:
        return {"state": "offline", "local_version": "3.3.3", "signature_verified": False}
    return await asyncio.to_thread(_check_online, 4.0)


@app.post("/api/install-update")
async def install_update():
    """Installs verified release update upon explicit user click."""
    if auto_updater is None:
        return {"state": "offline", "error": "Auto-updater unavailable"}
    if _legacy_updater():
        return {"state": "manual", "error": "This build's updater is too old for signed installs. Download the full PHARMAKON build from the GitHub release."}
    return await asyncio.to_thread(auto_updater.install_verified_update, 10.0)


@app.get("/api/presets")
def get_presets():
    return remaster_engine.PRESETS


@app.post("/api/split-and-master")
async def split_and_master_target(request: Request):
    try:
        body = await request.json()
        target_path = body.get("target_path", "").strip().strip('"').strip("'")
        custom_params = body.get("params", {})
        mode = body.get("mode", "pharmakon1")

        if target_path and not os.path.exists(target_path):
            rel_candidate = PROJECT_DIR / target_path
            if rel_candidate.exists():
                target_path = str(rel_candidate.resolve())

        if not target_path or not os.path.isfile(target_path):
            raise HTTPException(status_code=400, detail=f"Target audio file not found: {target_path}")

        params = dict(remaster_engine.DEFAULT_PARAMS)
        params.update(custom_params)
        params["mode"] = mode

        out_master, metrics, stems_dir = await asyncio.to_thread(
            remaster_engine.split_and_master_single_file, target_path, params
        )

        if not out_master or not os.path.isfile(out_master):
            raise HTTPException(status_code=500, detail="Split & stem mastering failed")

        track_name = os.path.splitext(os.path.basename(target_path))[0]
        out_dir = os.path.dirname(out_master)

        return {
            "success": True,
            "type": "split_stems",
            "original_path": target_path,
            "master_path": out_master,
            "delta_path": metrics.get("delta_path") if metrics else None,
            "output_dir": out_dir,
            "stems_dir": stems_dir,
            "report_path": metrics.get("report_path") if metrics else None,
            "track_name": track_name,
            "metrics": metrics
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/process")
async def process_target(request: Request):
    try:
        body = await request.json()
        target_path = body.get("target_path", "").strip().strip('"').strip("'")
        mode = body.get("mode", "pharmakon1")
        custom_params = body.get("params", {})

        if target_path and not os.path.exists(target_path):
            rel_candidate = PROJECT_DIR / target_path
            if rel_candidate.exists():
                target_path = str(rel_candidate.resolve())

        params = dict(remaster_engine.DEFAULT_PARAMS)
        params.update(custom_params)
        params["mode"] = mode

        if not target_path or not os.path.exists(target_path):
            raise HTTPException(status_code=400, detail=f"Target path not found: {target_path}")

        if os.path.isfile(target_path):
            out_file, metrics = await asyncio.to_thread(remaster_engine.process_single_file, target_path, params, False)
            if not out_file:
                raise HTTPException(status_code=500, detail="Processing failed")
            out_dir = os.path.dirname(out_file)
            return {
                "success": True,
                "type": "file",
                "original_path": target_path,
                "master_path": out_file,
                "delta_path": metrics.get("delta_path") if metrics else None,
                "output_dir": out_dir,
                "report_path": metrics.get("report_path") if metrics else None,
                "track_name": os.path.splitext(os.path.basename(target_path))[0],
                "metrics": metrics
            }
        elif os.path.isdir(target_path):
            master_path, metrics = await asyncio.to_thread(remaster_engine.process_stems_folder, target_path, params, False)
            if not master_path:
                raise HTTPException(status_code=500, detail="Stems processing failed")
            out_dir = os.path.dirname(master_path)
            raw_path = (metrics.get('raw_sum_path') if metrics else None) or os.path.join(out_dir, f"{os.path.basename(target_path)} - RAW_SUM.wav")
            return {
                "success": True,
                "type": "stems",
                "original_path": raw_path,
                "master_path": master_path,
                "delta_path": metrics.get("delta_path") if metrics else None,
                "output_dir": out_dir,
                "report_path": metrics.get("report_path") if metrics else None,
                "track_name": os.path.basename(target_path),
                "metrics": metrics
            }
        else:
            raise HTTPException(status_code=400, detail="Invalid target type")

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/upload-binary")
async def upload_binary(request: Request, filename: str):
    """Direct streaming binary upload with size limits and file extension validation."""
    clean_name = os.path.basename(filename)
    ext = Path(clean_name).suffix.lower()
    if ext not in ALLOWED_UPLOAD_EXTS:
        raise HTTPException(
            status_code=400,
            detail="Invalid file type. Only audio files and ZIP stem archives are permitted."
        )

    cl = request.headers.get("content-length")
    if cl and int(cl) > MAX_UPLOAD_SIZE:
        raise HTTPException(status_code=413, detail="File too large (exceeds 250 MB limit)")

    body = await request.body()
    if len(body) > MAX_UPLOAD_SIZE:
        raise HTTPException(status_code=413, detail="File too large (exceeds 250 MB limit)")

    save_path = UPLOAD_DIR / clean_name
    with open(save_path, "wb") as f:
        f.write(body)

    return {
        "success": True,
        "saved_path": str(save_path),
        "filename": clean_name,
        "size": len(body)
    }


@app.get("/api/stream")
def stream_audio(path: str):
    """Stream audio file for synchronized in-browser A/B comparison with path traversal guards."""
    clean_path = urllib.parse.unquote(path).strip().strip('"').strip("'")
    if clean_path.startswith("file:///"):
        clean_path = clean_path[8:]

    p = (PROJECT_DIR / clean_path).resolve() if not os.path.isabs(clean_path) else Path(clean_path).resolve()

    if not p.is_file():
        raise HTTPException(status_code=404, detail="Audio file not found")

    if p.suffix.lower() not in ALLOWED_AUDIO_EXTENSIONS:
        raise HTTPException(status_code=404, detail="File is not a supported audio stream")

    return FileResponse(str(p), media_type=f"audio/{p.suffix.lower().lstrip('.')}")


def _find_latest_mastering_report(clean_path: str = "") -> str:
    """Finds the requested report or the most recently modified MASTERING_REPORT.html."""
    if clean_path:
        p = (PROJECT_DIR / clean_path).resolve() if not os.path.isabs(clean_path) else Path(clean_path).resolve()
        if p.is_file() and p.suffix.lower() == ".html":
            return str(p)
        return ""

    search_dirs = [
        PROJECT_DIR / "uploads",
        PROJECT_DIR / "Remaster",
        PROJECT_DIR / "demo_audio",
        PROJECT_DIR,
    ]

    all_reports = []
    for sdir in search_dirs:
        try:
            if sdir.exists():
                for root, _, files in os.walk(str(sdir)):
                    for f in files:
                        if f.endswith("MASTERING_REPORT.html") or f.endswith("interactive_map.html"):
                            full = os.path.join(root, f)
                            if os.path.isfile(full):
                                all_reports.append((os.path.getmtime(full), full))
        except Exception:
            pass

    if all_reports:
        all_reports.sort(key=lambda x: x[0], reverse=True)
        return all_reports[0][1]

    return ""


@app.get("/api/report")
def get_mastering_report(path: str = ""):
    """Serves the standalone HTML Mastering Report & Certificate."""
    clean_path = urllib.parse.unquote(path).strip().strip('"').strip("'") if path else ""
    target_file = _find_latest_mastering_report(clean_path)
    if not target_file or not os.path.isfile(target_file):
        raise HTTPException(status_code=404, detail="Mastering report not found")
    return FileResponse(target_file, media_type="text/html")


@app.post("/api/open-report")
async def open_report_file(request: Request):
    """Opens HTML report in system default web browser. Rejects non-HTML files."""
    try:
        body = await request.json()
        raw_path = body.get("path", "").strip().strip('"').strip("'")
        if raw_path.startswith("file:///"):
            raw_path = raw_path[8:]
        clean_path = urllib.parse.unquote(raw_path)

        # Security check: Strictly forbid non-HTML files
        if clean_path:
            p_check = (PROJECT_DIR / clean_path).resolve() if not os.path.isabs(clean_path) else Path(clean_path).resolve()
            if p_check.suffix.lower() != ".html":
                return JSONResponse(
                    status_code=403,
                    content={"success": False, "error": "Access denied: only HTML reports may be opened"}
                )

        target_file = _find_latest_mastering_report(clean_path)
        if not target_file or not os.path.isfile(target_file):
            return JSONResponse(status_code=404, content={"success": False, "error": "Report not found on disk."})

        p = Path(target_file).resolve()
        if p.suffix.lower() != ".html":
            return JSONResponse(
                status_code=403,
                content={"success": False, "error": "Access denied: only HTML reports may be opened"}
            )

        target_file = str(p)
        if sys.platform == "win32":
            os.startfile(target_file)
            return {"success": True, "opened": target_file}
        if _nd().open_path(target_file):
            return {"success": True, "opened": target_file}

        return {"success": False, "error": "No program found to open the report"}
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.post("/api/save-track-map")
async def save_track_map(request: Request):
    """Saves edited track map metadata to track_map.json."""
    try:
        body = await request.json()
        target_path = body.get("target_path", "")
        track_map = body.get("track_map", {})

        if not track_map or not track_map.get("sections"):
            return {"success": False, "error": "Invalid track map data"}

        # Reports no longer carry a local path (DEV note 42): save next to the report that
        # sent the request. An explicit target_path (older reports) still works.
        if not target_path:
            rep_dir = _report_dir_for(request)
            if rep_dir is not None:
                target_path = str(rep_dir)

        if target_path and os.path.exists(target_path):
            if os.path.isfile(target_path):
                base_dir = os.path.dirname(target_path)
            else:
                base_dir = target_path
        else:
            base_dir = str(UPLOAD_DIR)

        remaster_dir = os.path.join(base_dir, "Remaster")
        save_dir = remaster_dir if os.path.exists(remaster_dir) else base_dir

        out_json_path = os.path.join(save_dir, "track_map.json")
        with open(out_json_path, "w", encoding="utf-8") as f_out:
            json.dump(track_map, f_out, indent=2)

        return {
            "success": True,
            "saved_json": out_json_path,
            "total_sections": len(track_map.get("sections", []))
        }
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.post("/api/save-image-as")
async def save_image_as(request: Request):
    try:
        import base64
        body = await request.json()
        default_name = body.get("filename", "MASTERING_CERTIFICATE.png")
        data_url = body.get("data_url", "")
        if "," in data_url:
            data_url = data_url.split(",", 1)[1]

        image_bytes = base64.b64decode(data_url)
        save_dest = await asyncio.to_thread(_run_save_image_dialog, default_name)

        if save_dest:
            save_dest = os.path.normpath(save_dest)
            with open(save_dest, "wb") as f:
                f.write(image_bytes)
            return {"success": True, "saved_path": save_dest, "filename": os.path.basename(save_dest)}
        return {"success": False, "cancelled": True}
    except Exception as e:
        return {"success": False, "error": str(e)}


def _run_save_image_dialog(default_name: str) -> str:
    if sys.platform == "darwin":
        return _nd().mac_save("PHARMAKON // Save Mastering Certificate Image As...", default_name, _default_dir("~/Pictures", "~/Desktop"), ".png")
    import tkinter as tk
    import tkinter.filedialog as fd
    root = tk.Tk()
    root.withdraw()
    root.attributes('-topmost', True)
    init_dir = os.path.expanduser("~/Pictures")
    if not os.path.exists(init_dir):
        init_dir = os.path.expanduser("~/Desktop")
    save_dest = fd.asksaveasfilename(
        title="PHARMAKON // Save Mastering Certificate Image As...",
        initialdir=init_dir,
        initialfile=default_name,
        defaultextension=".png",
        filetypes=[("PNG Image (*.png)", "*.png"), ("All Files (*.*)", "*.*")]
    )
    root.destroy()
    return save_dest


def _run_save_stems_zip_dialog(default_name: str) -> str:
    if sys.platform == "darwin":
        return _nd().mac_save("PHARMAKON // Save Stems Pack ZIP As...", default_name, _default_dir("~/Music", "~/Desktop"), ".zip")
    import tkinter as tk
    import tkinter.filedialog as fd
    root = tk.Tk()
    root.withdraw()
    root.attributes('-topmost', True)
    init_dir = os.path.expanduser("~/Music")
    if not os.path.exists(init_dir):
        init_dir = os.path.expanduser("~/Desktop")
    save_dest = fd.asksaveasfilename(
        title="PHARMAKON // Save Stems Pack ZIP As...",
        initialdir=init_dir,
        initialfile=default_name,
        defaultextension=".zip",
        filetypes=[("ZIP Archive (*.zip)", "*.zip"), ("All Files (*.*)", "*.*")]
    )
    root.destroy()
    return save_dest


@app.get("/api/download-stems")
async def download_stems_zip(stems_dir: str):
    import zipfile
    clean_dir = urllib.parse.unquote(stems_dir).strip().strip('"').strip("'")
    if not os.path.isabs(clean_dir):
        candidate = PROJECT_DIR / clean_dir
        if candidate.exists():
            clean_dir = str(candidate.resolve())

    if os.path.isfile(clean_dir):
        stem_cand = os.path.join(os.path.dirname(clean_dir), f"{os.path.splitext(os.path.basename(clean_dir))[0]}_Stems")
        if os.path.isdir(stem_cand):
            clean_dir = stem_cand
        else:
            split_dir, _ = await asyncio.to_thread(remaster_engine.split_audio_to_stems, clean_dir)
            clean_dir = split_dir
    elif not os.path.isdir(clean_dir):
        dot_idx = clean_dir.rfind('.')
        cand = (clean_dir[:dot_idx] + "_Stems") if dot_idx != -1 else (clean_dir + "_Stems")
        if os.path.isdir(cand):
            clean_dir = cand
        elif os.path.isfile(clean_dir):
            split_dir, _ = await asyncio.to_thread(remaster_engine.split_audio_to_stems, clean_dir)
            clean_dir = split_dir

    if not os.path.isdir(clean_dir):
        raise HTTPException(status_code=404, detail="Stems directory not found")

    track_name = os.path.basename(clean_dir).replace("_Stems", "")
    zip_filename = f"{track_name} - STEMS.zip"
    cached_zip = os.path.join(clean_dir, zip_filename)

    def _pack_zip():
        with zipfile.ZipFile(cached_zip, "w", zipfile.ZIP_STORED) as zf:
            for f in os.listdir(clean_dir):
                if f.lower().endswith(('.wav', '.flac', '.mp3', '.ogg')) and not f.startswith('.'):
                    if not f.endswith('.zip'):
                        fp = os.path.join(clean_dir, f)
                        if os.path.isfile(fp):
                            zf.write(fp, arcname=f)

    await asyncio.to_thread(_pack_zip)
    return FileResponse(cached_zip, media_type="application/zip", filename=zip_filename)


@app.post("/api/save-stems-as")
async def save_stems_zip_as(request: Request):
    try:
        import zipfile
        body = await request.json()
        stems_dir = body.get("stems_dir", "").strip().strip('"').strip("'")
        if not stems_dir or not os.path.isdir(stems_dir):
            candidate = PROJECT_DIR / stems_dir
            if candidate.is_dir():
                stems_dir = str(candidate.resolve())

        if not stems_dir or not os.path.isdir(stems_dir):
            return {"success": False, "error": f"Stems directory not found: {stems_dir}"}

        track_name = os.path.basename(stems_dir).replace("_Stems", "")
        default_name = f"{track_name} - STEMS.zip"
        save_dest = await asyncio.to_thread(_run_save_stems_zip_dialog, default_name)

        if save_dest:
            save_dest = os.path.normpath(save_dest)
            with zipfile.ZipFile(save_dest, "w", zipfile.ZIP_DEFLATED) as zip_file:
                for f in os.listdir(stems_dir):
                    if f.lower().endswith(('.wav', '.flac', '.mp3', '.ogg')) and not f.startswith('.'):
                        fp = os.path.join(stems_dir, f)
                        if os.path.isfile(fp):
                            zip_file.write(fp, arcname=f)
            return {"success": True, "saved_path": save_dest, "filename": os.path.basename(save_dest)}
        return {"success": False, "cancelled": True}
    except Exception as e:
        return {"success": False, "error": str(e)}


def _run_save_as_dialog(master_path: str) -> str:
    if sys.platform == "darwin":
        return _nd().mac_save("PHARMAKON // Save Lossless Master As...", os.path.basename(master_path), _default_dir("~/Music", "~/Desktop"), ".wav")
    import tkinter as tk
    import tkinter.filedialog as fd
    root = tk.Tk()
    root.withdraw()
    root.attributes('-topmost', True)
    default_name = os.path.basename(master_path)
    init_dir = os.path.expanduser("~/Music")
    if not os.path.exists(init_dir):
        init_dir = os.path.expanduser("~/Desktop")
    save_dest = fd.asksaveasfilename(
        title="PHARMAKON // Save Lossless Master As...",
        initialdir=init_dir,
        initialfile=default_name,
        defaultextension=".wav",
        filetypes=[("WAV Lossless Audio (*.wav)", "*.wav"), ("All Files (*.*)", "*.*")]
    )
    root.destroy()
    return save_dest


@app.post("/api/save-as")
async def save_master_as(request: Request):
    try:
        body = await request.json()
        master_path = body.get("master_path", "").strip().strip('"').strip("'")
        master_path = urllib.parse.unquote(master_path)
        if master_path.startswith("file:///"):
            master_path = master_path[8:]

        if master_path and not os.path.isabs(master_path):
            candidate = PROJECT_DIR / master_path
            if candidate.exists():
                master_path = str(candidate.resolve())

        if not master_path or not os.path.isfile(master_path):
            raise HTTPException(status_code=400, detail="Master audio file not found")

        save_dest = await asyncio.to_thread(_run_save_as_dialog, master_path)
        if save_dest:
            save_dest = os.path.normpath(save_dest)
            shutil.copy2(master_path, save_dest)
            return {"success": True, "saved_path": save_dest, "filename": os.path.basename(save_dest)}
        return {"success": False, "cancelled": True}
    except Exception as e:
        return {"success": False, "error": str(e)}


def _run_save_delta_dialog(delta_path: str) -> str:
    if sys.platform == "darwin":
        return _nd().mac_save("PHARMAKON // Save Extracted Poison Delta As...", os.path.basename(delta_path), _default_dir("~/Music", "~/Desktop"), ".wav")
    import tkinter as tk
    import tkinter.filedialog as fd
    root = tk.Tk()
    root.withdraw()
    root.attributes('-topmost', True)
    default_name = os.path.basename(delta_path)
    init_dir = os.path.expanduser("~/Music")
    if not os.path.exists(init_dir):
        init_dir = os.path.expanduser("~/Desktop")
    save_dest = fd.asksaveasfilename(
        title="PHARMAKON // Save Extracted Poison Delta As...",
        initialdir=init_dir,
        initialfile=default_name,
        defaultextension=".wav",
        filetypes=[("WAV Lossless Audio (*.wav)", "*.wav"), ("All Files (*.*)", "*.*")]
    )
    root.destroy()
    return save_dest


@app.post("/api/save-delta-as")
async def save_delta_as(request: Request):
    try:
        body = await request.json()
        delta_path = body.get("delta_path", "").strip().strip('"').strip("'")
        delta_path = urllib.parse.unquote(delta_path)
        if delta_path.startswith("file:///"):
            delta_path = delta_path[8:]

        if delta_path and not os.path.isabs(delta_path):
            candidate = PROJECT_DIR / delta_path
            if candidate.exists():
                delta_path = str(candidate.resolve())

        if not delta_path or not os.path.isfile(delta_path):
            master_path = body.get("master_path", "").strip().strip('"').strip("'")
            if master_path:
                cand = os.path.join(
                    os.path.dirname(master_path),
                    f"{os.path.splitext(os.path.basename(master_path))[0].replace(' - STUDIO_REMASTER', '')} - DELTA_POISON.wav"
                )
                if os.path.isfile(cand):
                    delta_path = cand

        if not delta_path or not os.path.isfile(delta_path):
            raise HTTPException(status_code=400, detail="Delta audio file not found")

        save_dest = await asyncio.to_thread(_run_save_delta_dialog, delta_path)
        if save_dest:
            save_dest = os.path.normpath(save_dest)
            shutil.copy2(delta_path, save_dest)
            return {"success": True, "saved_path": save_dest, "filename": os.path.basename(save_dest)}
        return {"success": False, "cancelled": True}
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.get("/api/download-delta")
def download_delta_audio(path: str):
    clean_path = urllib.parse.unquote(path).strip().strip('"').strip("'")
    if not os.path.isabs(clean_path):
        cand = PROJECT_DIR / clean_path
        if cand.exists():
            clean_path = str(cand.resolve())

    if not os.path.isfile(clean_path):
        if os.path.exists(os.path.dirname(clean_path)):
            cand = os.path.join(
                os.path.dirname(clean_path),
                f"{os.path.splitext(os.path.basename(clean_path))[0].replace(' - STUDIO_REMASTER', '')} - DELTA_POISON.wav"
            )
            if os.path.isfile(cand):
                clean_path = cand

    if not os.path.isfile(clean_path):
        raise HTTPException(status_code=404, detail="Delta audio file not found")

    return FileResponse(clean_path, media_type="audio/wav", filename=os.path.basename(clean_path))


@app.post("/api/reveal")
async def reveal_in_explorer(request: Request):
    """Reveals target file or folder in native Windows Explorer. Refuses non-existent paths."""
    try:
        body = await request.json()
        target_path = body.get("path", "").strip().strip('"').strip("'")
        if not target_path:
            return JSONResponse(status_code=404, content={"success": False, "error": "No path provided"})

        target_path = urllib.parse.unquote(target_path)
        if target_path.startswith("file:///"):
            target_path = target_path[8:]

        if not os.path.isabs(target_path):
            p = (PROJECT_DIR / target_path).resolve()
        else:
            p = Path(target_path).resolve()

        if not p.exists():
            return JSONResponse(status_code=404, content={"success": False, "error": f"Path not found: {target_path}"})

        if sys.platform == "win32":
            target_str = str(p)
            if p.is_file():
                subprocess.Popen(["explorer", f"/select,{target_str}"])
                return {"success": True, "opened": target_str}
            elif p.is_dir():
                subprocess.Popen(["explorer", target_str])
                return {"success": True, "opened": target_str}
        elif _nd().reveal_path(str(p)):
            return {"success": True, "opened": str(p)}

        return {"success": False, "error": "No file manager found"}
    except Exception as e:
        return JSONResponse(status_code=500, content={"success": False, "error": str(e)})


# Mount static files for the UI
STATIC_DIR = SCRIPT_DIR / "static"
if getattr(sys, 'frozen', False):
    if not STATIC_DIR.exists():
        if (BASE_DIR / "gui" / "static").exists():
            STATIC_DIR = BASE_DIR / "gui" / "static"
        elif (PROJECT_DIR / "gui" / "static").exists():
            STATIC_DIR = PROJECT_DIR / "gui" / "static"
        elif (BASE_DIR / "static").exists():
            STATIC_DIR = BASE_DIR / "static"
STATIC_DIR.mkdir(exist_ok=True)


def _report_dir_for(request: Request):
    """Folder of the report page that issued this request (its Referer), else of the latest report."""
    ref = request.headers.get("referer", "")
    rep_path = ""
    if ref:
        u = urllib.parse.urlparse(ref)
        if u.path.rstrip("/") == "/api/report":
            rep_path = urllib.parse.parse_qs(u.query).get("path", [""])[0].strip().strip('"').strip("'")
    rep = _find_latest_mastering_report(rep_path)
    return Path(rep).resolve().parent if rep else None


def _audio_response(p: Path):
    ext = p.suffix.lower()
    if ext not in ALLOWED_AUDIO_EXTENSIONS or not p.is_file():
        raise HTTPException(status_code=404, detail="Resource not found")
    return FileResponse(str(p), media_type=f"audio/{ext.lstrip('.')}")


@app.get("/api/report-audio")
def report_relative_audio(rel: str, request: Request):
    """Audio referenced by a report with a path relative to the report (e.g. ../Track.wav).
    Reports carry no absolute local paths; this resolves them against the report's folder."""
    clean = urllib.parse.unquote(rel).strip().replace("\\", "/")
    base = _report_dir_for(request)
    if not clean or base is None or os.path.isabs(clean) or clean.startswith("file:"):
        raise HTTPException(status_code=404, detail="Resource not found")
    return _audio_response((base / clean).resolve())


# Catch-all for GET /api/<file>: a report served at /api/report?path=... asks for its
# "./Track - STUDIO_REMASTER.wav" here. It must stay the LAST GET /api route: FastAPI
# matches in order, so any GET /api route defined below it would never be reached.
@app.get("/api/{filename:path}")
def stream_relative_audio(filename: str, request: Request):
    """Audio next to the report that asked for it. Resolved in that report's folder only:
    matching a bare file name across the project served the wrong track when two folders
    (or a backup) held the same name, and walked the whole tree on every request."""
    clean_name = urllib.parse.unquote(filename).strip()
    if ".." in clean_name or "\\" in clean_name or "/" in clean_name:
        raise HTTPException(status_code=403, detail="Access denied")
    base = _report_dir_for(request)
    if base is None:
        raise HTTPException(status_code=404, detail="Resource not found")
    return _audio_response((base / clean_name).resolve())


@app.get("/static/{asset_path:path}")
def serve_static_overlay(asset_path: str):
    """Secure static file server preventing path traversal."""
    unquoted = urllib.parse.unquote(asset_path)
    if ".." in unquoted or "\\\\" in unquoted:
        raise HTTPException(status_code=404, detail="Static asset not found")

    clean_rel = unquoted.lstrip("/\\")
    eff_dir = auto_updater.get_effective_static_dir(STATIC_DIR) if auto_updater is not None else STATIC_DIR

    for root_cand in (eff_dir, STATIC_DIR):
        target_f = (root_cand / clean_rel).resolve()
        try:
            if not target_f.is_relative_to(root_cand.resolve()):
                raise HTTPException(status_code=404, detail="Static asset not found")
        except AttributeError:
            # Fallback for Python < 3.9 if needed
            if not str(target_f).startswith(str(root_cand.resolve())):
                raise HTTPException(status_code=404, detail="Static asset not found")

        if target_f.is_file():
            headers = {"Cache-Control": "no-cache"} if clean_rel.endswith((".js", ".css", ".html")) else {}
            return FileResponse(str(target_f), headers=headers)

    raise HTTPException(status_code=404, detail="Static asset not found")


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.post("/api/shutdown")
def shutdown():
    import threading, time
    def delayed_exit():
        time.sleep(0.5)
        os._exit(0)
    threading.Thread(target=delayed_exit, daemon=True).start()
    return {"status": "shutting_down"}


@app.get("/")
def get_index():
    eff_dir = auto_updater.get_effective_static_dir(STATIC_DIR) if auto_updater is not None else STATIC_DIR
    index_file = eff_dir / "index.html"
    if not index_file.exists():
        index_file = STATIC_DIR / "index.html"
    if index_file.exists():
        resp = FileResponse(
            str(index_file),
            headers={
                "Cache-Control": "no-cache, no-store, must-revalidate",
                "Pragma": "no-cache",
                "Expires": "0"
            }
        )
        resp.set_cookie(
            key="pharmakon_session_token",
            value=SESSION_TOKEN,
            samesite="strict",
            httponly=False
        )
        return resp
    return HTMLResponse("<h1>PHARMAKON Studio Console</h1><p>UI initializing...</p>")


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=7860, reload=False)
