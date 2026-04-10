# 📱 ScreenDitto

ScreenDitto is a high-performance, wireless mirroring client. It leverages a custom background bridge to run the industry-standard `scrcpy` server without requiring the native Android "Wireless Debugging" feature (ADB-over-Wi-Fi pairing) for ongoing sessions.

> [!IMPORTANT]
> **Zero-ADB Persistence:** Once initialized via the setup script (over USB or temporary ADB), the background bridge remains active, allowing you to mirror and control your device wirelessly without keeping an ADB connection open on your PC.

---

## ✨ Key Features

- 🚀 **One-Tap Wireless:** Connect instantly without pairing codes or LADB.
- 📺 **Premium Video:** High-quality H.264 stream with Zero-Copy OpenGL rendering.
- 🔊 **Live Audio:** Direct PCM audio streaming from your device.
* 🖱️ **Full Control:** Seamless touch, mouse, and keyboard interaction.

---

## 🛠️ Prerequisites

- **Windows PC** (Supports Hardware Acceleration via Intel QSV).
- **Python 3.10+**.
- **ADB** (Only required for the initial one-time setup).

---

## 📦 Installation

Clone the repository to your local machine:

```powershell
git clone https://github.com/Eevee8340/ScreenDitto.git
cd ScreenDitto
```

---

## 🚀 Getting Started

### 1. Initialization
Connect your phone via USB (just once) and run the automated setup:

```powershell
.\setup.ps1
```

### 2. Wireless Launch
Once the setup is done, you can disconnect the cable. Open the **ScreenDitto** app on your phone, click **"Enable PC Connections"**, and launch the client from your PC:

```powershell
.\.venv\Scripts\python.exe main.py --ip <YOUR_PHONE_IP>
```

*Built with ❤️ for the Oshaport ecosystem.*
