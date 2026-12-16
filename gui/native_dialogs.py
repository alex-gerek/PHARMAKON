"""Native file dialogs and "open / reveal" actions for macOS and Linux.

Windows keeps its tkinter dialogs and Explorer calls in gui/server.py unchanged.
On macOS tkinter must run on the main thread, and the server calls dialogs from
worker threads (a Tk window there aborts the whole process), so macOS uses the
system dialogs through osascript instead. Linux uses tkinter when it can, else zenity.
"""
import os
import shutil
import subprocess
import sys


def _as_str(text: str) -> str:
    """AppleScript string literal."""
    return '"' + str(text).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _osascript(script: str) -> str:
    """Runs AppleScript; returns stdout stripped, or "" on cancel or error."""
    try:
        r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=600)
    except Exception:
        return ""
    if r.returncode != 0:          # -128 = user cancelled
        return ""
    return r.stdout.strip()


def _location(init_dir: str) -> str:
    if init_dir and os.path.isdir(init_dir):
        return f" default location (POSIX file {_as_str(init_dir)})"
    return ""


def mac_choose(mode: str, title: str, init_dir: str = "") -> str:
    kind = "choose folder" if mode == "folder" else "choose file"
    return _osascript(f"POSIX path of ({kind} with prompt {_as_str(title)}{_location(init_dir)})")


def mac_save(title: str, default_name: str, init_dir: str = "", ext: str = "") -> str:
    path = _osascript(
        f"POSIX path of (choose file name with prompt {_as_str(title)} "
        f"default name {_as_str(default_name)}{_location(init_dir)})"
    )
    if path and ext and not path.lower().endswith(ext.lower()):
        path += ext
    return path


def linux_zenity_choose(mode: str, title: str, init_dir: str = "") -> str:
    if not shutil.which("zenity"):
        return ""
    cmd = ["zenity", "--file-selection", f"--title={title}"]
    if mode == "folder":
        cmd.append("--directory")
    if init_dir:
        cmd.append(f"--filename={init_dir.rstrip('/')}/")
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        return r.stdout.strip() if r.returncode == 0 else ""
    except Exception:
        return ""


def open_path(path: str) -> bool:
    """Opens a file or folder with the system default app (macOS: open, Linux: xdg-open)."""
    cmd = ["open", path] if sys.platform == "darwin" else (["xdg-open", path] if shutil.which("xdg-open") else None)
    if not cmd:
        return False
    try:
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception:
        return False


def reveal_path(path: str) -> bool:
    """Shows a file in Finder (selected) or opens its folder on Linux."""
    if sys.platform == "darwin":
        cmd = ["open", "-R", path] if os.path.isfile(path) else ["open", path]
        try:
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except Exception:
            return False
    return open_path(path if os.path.isdir(path) else os.path.dirname(path))
