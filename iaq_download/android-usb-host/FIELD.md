# IAQ USB Host — field notes (S25 Ultra)

**App id:** `work.ckck.iaq.usbhost`  
**Path:** `C:\Users\Snowman\Documents\Project\iaq_download\android-usb-host`  
**Plan:** Project store `docs/android-usb-host-app-plan.md` (§0 M1 requirements)

## Build debug APK (HP with Android SDK + JDK 17)

```powershell
$env:ANDROID_HOME = "$env:LOCALAPPDATA\Android\Sdk"   # adjust if needed
$env:JAVA_HOME = "C:\Program Files\Android\Android Studio\jbr"  # or Temurin 17

Set-Location C:\Users\Snowman\Documents\Project\iaq_download\android-usb-host
npm i
npm run build
npx cap sync android
Set-Location android
.\gradlew.bat assembleDebug
```

**APK out:**

`C:\Users\Snowman\Documents\Project\iaq_download\android-usb-host\android\app\build\outputs\apk\debug\app-debug.apk`

## Install on Galaxy S25 Ultra

1. On phone: **Settings → Developer options → USB debugging** ON.  
2. Allow install from this computer / unknown apps if prompted.  
3. Connect S25 to HP with a **data** USB-C cable (not charge-only).  
4. From HP:

```powershell
adb devices
adb install -r "C:\Users\Snowman\Documents\Project\iaq_download\android-usb-host\android\app\build\outputs\apk\debug\app-debug.apk"
```

5. Unplug PC cable. Plug instrument via **OTG + data** cable.  
6. Open **IAQ USB Host** → grant USB permission when prompted → Connect AM520 or 7545 → catalog → download → Share.

## M1 checklist

- [ ] AM520 identify + catalog + CSV share  
- [ ] 7545 identify + catalog + CSV share (native bulk IN)  
- [ ] KeepAwake stays on during long download  
- [ ] Share uses Filesystem Cache + Share sheet (not browser file share)

## Notes

- Protocol/CSV modules are **aliased** from `../android-web-downloader/src` — do not fork.  
- Web downloader remains AM520 fallback in Chrome.  
- This HP scaffold machine had **no JDK / ANDROID_SDK** at first scaffold; APK must be built where SDK exists.
