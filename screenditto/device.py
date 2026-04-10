"""
screenditto/device.py — ShellBridge command helpers for ScreenDitto Standalone.
"""

import base64
import os
import socket

# ── Configuration Constants ───────────────────────────────────────────────────
BRIDGE_PORT   = 8003
SCRCPY_PORT   = 27183          # TcpBridge dials the PC on this port
SCRCPY_SERVER = "scrcpy-server-v3.1"
BRIDGE_APK_NAME = "screenditto-bridge.apk"

DEVICE_PATH   = f"/data/local/tmp/{SCRCPY_SERVER}"
BRIDGE_APK_PATH = f"/data/local/tmp/{BRIDGE_APK_NAME}"

MAX_SIZE      = 0              # 0 = native resolution (no downscale)
BIT_RATE      = "8M"
MAX_FPS       = 60

# Stable path for the scrcpy-server binary on disk
_THIS_DIR     = os.path.dirname(os.path.abspath(__file__))
_BIN_DIR      = os.path.join(os.path.dirname(_THIS_DIR), "bin")
_SERVER_BIN_PATH = os.path.join(_BIN_DIR, SCRCPY_SERVER)
_BRIDGE_BIN_PATH = os.path.join(os.path.dirname(_THIS_DIR), "android", "app", "build", "outputs", "apk", "debug", "app-debug.apk")

# ── Bridge client ─────────────────────────────────────────────────────────────

def send_cmd(device_ip: str, cmd: str, timeout: int = 12) -> str:
    """Send a shell command to the ShellBridge and return its output."""
    with socket.create_connection((device_ip, BRIDGE_PORT), timeout=timeout) as s:
        s.sendall((cmd + "\n").encode())
        s.shutdown(socket.SHUT_WR)
        return s.makefile().read().strip()

def bridge_alive(device_ip: str) -> bool:
    try:
        result = send_cmd(device_ip, "CHECK_ALIVE", timeout=4)
        return result == "alive"
    except Exception:
        return False

# ── Server binary ─────────────────────────────────────────────────────────────

def ensure_server(device_ip: str) -> bool:
    """Push scrcpy-server to device if not already present."""
    result = send_cmd(device_ip, "CHECK_SERVER").strip()
    if result == "ok":
        return True

    if not os.path.exists(_SERVER_BIN_PATH):
        print(f"[ScreenDitto] scrcpy-server binary not found at: {_SERVER_BIN_PATH}")
        return False

    size = os.path.getsize(_SERVER_BIN_PATH)
    print(f"[ScreenDitto] Uploading {SCRCPY_SERVER} ({size:,} bytes)… ", end="", flush=True)

    b64   = base64.b64encode(open(_SERVER_BIN_PATH, "rb").read()).decode()
    chunk = 61440

    send_cmd(device_ip, "CLEAN_TMP", timeout=5)
    for off in range(0, len(b64), chunk):
        send_cmd(device_ip, f"APPEND_TMP {b64[off:off+chunk]}", timeout=30)
        print(".", end="", flush=True)

    ok = send_cmd(
        device_ip,
        "DECODE_SERVER",
        timeout=60,
    )
    if "ok" in ok:
        print(" OK")
        return True

    print(f"\n[ScreenDitto] Upload failed: {ok}")
    return False

# ── Process management ────────────────────────────────────────────────────────

def kill_stale(device_ip: str):
    """Kill any running scrcpy-server and TcpBridge processes on the device."""
    send_cmd(
        device_ip,
        "KILL_STALE",
        timeout=5,
    )

def start_processes(device_ip: str, windows_ip: str, max_size: int = MAX_SIZE):
    send_cmd(device_ip, f"START_PROCESSES {windows_ip} {max_size}", timeout=10)

def get_local_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"

def cleanup(device_ip: str):
    try:
        kill_stale(device_ip)
    except Exception:
        pass
