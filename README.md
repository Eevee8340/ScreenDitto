# ScreenDitto

ScreenDitto is a wireless standalone client for Android screen mirroring and control. It utilizes `scrcpy` and a custom Android shell bridge to provide a seamless screen mirroring experience over TCP, featuring both video and audio forwarding.

## Features

- **Wireless Mirroring:** Connect to your Android device over Wi-Fi.
- **Low Latency Video:** Hardware and software H.264 decoding with zero-copy OpenGL rendering via PyQt6.
- **Audio Forwarding:** Streams raw PCM audio directly from the device.
- **Input Control:** Full support for touch, mouse, and keyboard event injection.
- **Companion App:** Includes an Android app (`Oshaport`) to easily toggle incoming PC connections.

## Prerequisites

- **Python 3.10+**
- **Android SDK (ADB)** installed and in your system PATH.
- An Android device with **USB Debugging** or **Wireless Debugging** enabled.

## Setup & Installation

The project includes a PowerShell setup script that automatically creates a Python virtual environment, installs dependencies, builds the Android bridge component, and pushes the necessary binaries to your device.

1. Connect your Android device via USB or ensure it is accessible via `adb` over Wi-Fi.
2. Run the setup script:

```powershell
.\setup.ps1
```

## Usage

Once setup is complete, you can start the ScreenDitto client by providing your device's IP address:

```powershell
.\.venv\Scripts\python.exe main.py --ip <DEVICE_IP>
```

You can also use the companion app installed on your Android device to manage connection permissions.
