#!/usr/bin/env bash
# PHARMAKON for macOS and Linux (run from the source folder).
#   ./scripts/run_mac_linux.sh              opens the studio console in your browser
#   ./scripts/run_mac_linux.sh --stop       stops the console
#   ./scripts/run_mac_linux.sh <file|dir>   command-line mastering of a file or a stems folder
set -e
DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )/.." && pwd )"
VENV="$DIR/.venv"
LOG="$DIR/.pharmakon_server.log"

echo "========================================================"
echo "      PHARMAKON // AUDIO ANTIDOTE & MASTERING DSP"
echo "========================================================"

PYTHON=""
for cand in python3.13 python3.12 python3.11 python3.10 python3.9 python3; do
    if command -v "$cand" >/dev/null 2>&1 && "$cand" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' 2>/dev/null; then
        PYTHON="$cand"; break
    fi
done
if [ -z "$PYTHON" ]; then
    echo "[ERROR] Python 3.9+ not found. macOS: install it from python.org or 'brew install python'."
    echo "        Linux: install python3 and python3-venv with your package manager."
    exit 1
fi

# Private environment inside the PHARMAKON folder: nothing is installed system-wide
if [ ! -x "$VENV/bin/python" ]; then
    echo "[SETUP] First run: creating a Python environment in $VENV ..."
    "$PYTHON" -m venv "$VENV" || { echo "[ERROR] Could not create a venv (Linux: install python3-venv)."; exit 1; }
fi
PY="$VENV/bin/python"
STAMP="$VENV/.requirements.sha"
REQ_SHA="$( cksum "$DIR/requirements.txt" | cut -d' ' -f1 )"
if [ ! -f "$STAMP" ] || [ "$(cat "$STAMP")" != "$REQ_SHA" ]; then
    echo "[SETUP] Installing DSP libraries (numpy, scipy, soundfile, fastapi, uvicorn, cryptography)..."
    "$PY" -m pip install --upgrade pip >/dev/null
    "$PY" -m pip install -r "$DIR/requirements.txt"
    echo "$REQ_SHA" > "$STAMP"
fi

cd "$DIR"
if [ "$1" = "--stop" ]; then
    "$PY" launcher.pyw --stop
    exit 0
fi

if [ -n "$1" ]; then
    "$PY" remaster_engine.py "$1"
    exit $?
fi

# Console: the server keeps running after this window closes (nohup); stop it with --stop
echo "[START] Opening the studio console at http://127.0.0.1:7860 ..."
nohup "$PY" launcher.pyw > "$LOG" 2>&1 &
for _ in $(seq 1 60); do
    if curl -s -o /dev/null http://127.0.0.1:7860/api/system-info 2>/dev/null; then
        echo "[READY] Console is running. Stop it with: ./scripts/run_mac_linux.sh --stop"
        exit 0
    fi
    sleep 1
done
echo "[WARN] The console did not answer within 60 s. Log: $LOG"
exit 1
