import argparse
import sys
import threading
import time
import socket
import ctypes
import os

from PyQt6.QtWidgets import QApplication
from PyQt6.QtGui import QIcon

from screenditto.device import (
    bridge_alive, ensure_server, kill_stale, start_processes,
    get_local_ip, SCRCPY_PORT, cleanup
)
from screenditto.client import (
    accept_connections, run_audio, MirrorWindow, VideoDecoderThread
)

def launch_scrcpy(device_ip: str):
    windows_ip = get_local_ip()
    print(f"[ScreenDitto] Device: {device_ip}  PC: {windows_ip}")

    print("[ScreenDitto] Preflight check... ", end="", flush=True)
    if not bridge_alive(device_ip):
        print("FAILED")
        print("ShellBridge not responding. Have you run setup.ps1?")
        sys.exit(1)

    print("OK")

    print("[ScreenDitto] Checking scrcpy-server on device... ", end="", flush=True)
    if not ensure_server(device_ip):
        print("FAILED to verify or push scrcpy-server.")
        sys.exit(1)
    
    print("OK")

    kill_stale(device_ip)
    start_processes(device_ip, windows_ip)

    return accept_connections(SCRCPY_PORT, use_audio=True)

def main():
    parser = argparse.ArgumentParser(description="ScreenDitto Wireless Standalone Client")
    parser.add_argument("--ip", type=str, required=True, help="IP address of the Android device")
    args = parser.parse_args()

    # Fix for Windows taskbar icon grouping
    try:
        myappid = 'com.oshaport.screenditto.standalone.1.0'
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(myappid)
    except Exception:
        pass

    app = QApplication(sys.argv)
    
    # Set global application icon
    icon_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "screenditto", "assets", "logo.png")
    if os.path.exists(icon_path):
        app.setWindowIcon(QIcon(icon_path))

    try:
        video_conn, ctrl_conn, audio_conn = launch_scrcpy(args.ip)
    except Exception as e:
        print(f"Connection failed: {e}")
        cleanup(args.ip)
        sys.exit(1)

    if audio_conn:
        threading.Thread(target=run_audio, args=(audio_conn,), daemon=True).start()

    def on_closed():
        print("[ScreenDitto] Window closed. Cleaning up...")
        cleanup(args.ip)
        app.quit()

    try:
        window = MirrorWindow(ctrl_conn, on_closed=on_closed)
        decoder = VideoDecoderThread(video_conn, on_frame=window.update_frame, on_finished=on_closed)

        window.show()
        decoder.start()

        sys.exit(app.exec())
    except KeyboardInterrupt:
        cleanup(args.ip)
        app.quit()

if __name__ == "__main__":
    main()
