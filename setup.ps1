# ScreenDitto Setup & Health Check Script
# Ensures that ShellBridge and dependencies are pushed to the device via ADB

$package = "com.oshaport.screenditto"
$bridgeClass = "com.oshaport.screenditto.ShellBridge"
$bridgePort = 8003

Write-Host "--- ScreenDitto Standalone Setup ---" -ForegroundColor Cyan

# 1. Check for ADB device
$device = adb devices | Select-String "device$"
if (-not $device) {
    Write-Host "Error: No Android device detected via ADB. Connect device via USB or Wireless debugging first." -ForegroundColor Red
    exit
}
$serial = $device.ToString().Split("`t")[0].Trim()
Write-Host "Device detected: $serial" -ForegroundColor Green

# 2. Check Python Environment
Write-Host "Checking Windows dependencies..." -ForegroundColor Cyan
if (-not (Test-Path ".venv")) {
    Write-Host "Creating Python virtual environment..." -ForegroundColor Yellow
    python -m venv .venv
}
Write-Host "Updating requirements..." -ForegroundColor Gray
& ".\.venv\Scripts\python.exe" -m pip install -r requirements.txt --quiet
Write-Host "Python: OK" -ForegroundColor Green

# 3. Build & Push Bridge APK
Write-Host "Building Bridge APK..." -ForegroundColor Cyan
Push-Location android
.\gradlew.bat assembleDebug
Pop-Location

$BridgeApkSrc = "android\app\build\outputs\apk\debug\app-debug.apk"
$BridgeApkDst = "/data/local/tmp/screenditto-bridge.apk"
if (-not (Test-Path $BridgeApkSrc)) {
    Write-Host "Error: Build failed! APK not found." -ForegroundColor Red
    exit
}

Write-Host "Installing ScreenDitto Android UI onto the device..." -ForegroundColor Yellow
& adb -s $serial install -r -d $BridgeApkSrc | Out-Null
Write-Host "Android UI: OK" -ForegroundColor Green

Write-Host "Pushing Bridge APK as classpath bundle..." -ForegroundColor Yellow
& adb -s $serial push $BridgeApkSrc $BridgeApkDst | Out-Null
Write-Host "Bridge Bundle: OK" -ForegroundColor Green


# 4. Check & Push scrcpy-server
$ScrcpyServerSrc = "bin\scrcpy-server-v3.1"
$ScrcpyServerDst = "/data/local/tmp/scrcpy-server-v3.1"
if (-not (Test-Path $ScrcpyServerSrc)) {
    Write-Host "Error: scrcpy-server binary not found at $ScrcpyServerSrc" -ForegroundColor Red
    exit
}
Write-Host "Pushing scrcpy-server..." -ForegroundColor Yellow
& adb -s $serial push $ScrcpyServerSrc $ScrcpyServerDst | Out-Null
& adb -s $serial shell "chmod +x $ScrcpyServerDst" | Out-Null
Write-Host "Scrcpy Server: OK" -ForegroundColor Green

# 5. Start ShellBridge
$netstat = adb -s $serial shell "netstat -an | grep $bridgePort"
if ($netstat -like "*LISTEN*") {
    Write-Host "Shell Bridge: ALREADY RUNNING (Port $bridgePort)" -ForegroundColor Green
} else {
    Write-Host "Starting Shell Bridge (Background)..." -ForegroundColor Yellow
    $startCmd = "export ANDROID_DATA=/data/local/tmp; export CLASSPATH=$BridgeApkDst; nohup app_process /system/bin $bridgeClass > /dev/null 2>&1 &"
    adb -s $serial shell $startCmd
    
    Start-Sleep -Seconds 2
    $netstatVerify = adb -s $serial shell "netstat -an | grep $bridgePort"
    if ($netstatVerify -like "*LISTEN*") {
        Write-Host "Shell Bridge: STARTED (Port $bridgePort)" -ForegroundColor Green
    } else {
        Write-Host "Error: Failed to start Shell Bridge. Check Logcat." -ForegroundColor Red
    }
}

Write-Host "--- Setup Complete! ---" -ForegroundColor Cyan
Write-Host "You can now run: .\.venv\Scripts\python.exe main.py --ip <DEVICE_IP>" -ForegroundColor White
Write-Host "You can also open the 'ScreenDitto' app on your phone to toggle traffic or verify status." -ForegroundColor White
