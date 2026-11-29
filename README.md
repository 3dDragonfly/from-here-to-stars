# From Here to Stars

Turn a phone into an astrophotography camera: capture a series, bring the original
images to your computer, align the stars, and inspect the resulting stack.

**Public developer preview · Windows · physically tested with a Galaxy S10e.**
The desktop interface is currently in Danish. Setup is manual; this is source
code for early testers, not a packaged installer.

![From Here to Stars control panel displaying a saved S10e star-field stack](docs/images/control-panel.png)

*The panel displays a real saved 10-frame S10e RAW stack. This is an offline
view of recorded images, not a live connection. Display stretching makes faint
structure visible; no stars were generated or added.*

[Try the preview](#try-the-preview) · [Report a problem](https://github.com/3dDragonfly/from-here-to-stars/issues/new) · [How to help](CONTRIBUTING.md) · [Roadmap](TODO.txt)

## What works now

- A Windows control panel for capture, transfer, focus checks and image viewing.
- Direct Samsung Pro control over USB or paired Wi-Fi/ADB, without Phone Link.
- JPEG + DNG transfer with SHA-256 verification, preserving phone originals.
- An incremental aligned JPEG preview, plus a separate full-resolution RAW stack.
- Quality-weighted MAD and Winsorized integration, preserving linear masters.
- Mouse-wheel zoom, drag-to-pan, scrollbars and a true 100% image view.
- A local authenticated API for scripts and assistants using the same capture queue.

The current capture adapters expect an S10e. Other Android phones and iPhone are
**planned**, not supported yet. Bluetooth camera control, automatic connection
failover, mount control and prediction through clouds are also planned. Full RAW
live stacking is not implemented; the current live preview uses reduced JPEGs.

## Measured on the development phone

Reference device: **Samsung Galaxy S10e SM-G970F, Android 12**.

| Check | Observed result |
| --- | --- |
| Samsung Pro via Wi-Fi | 10 s, ISO 800, f/1.5, JPEG + 4032×3024 DNG; matching checksums |
| One capture through the main panel | 25 s including 10 s exposure, transfer and preview |
| USB file transfer | 24.7 MB DNG, three checked transfers, median 0.775 s / 31.85 MB/s |
| Main-panel capture via USB | One JPEG + DNG, 10 s / ISO 800 / f/1.5, verified hashes; 24.9 s total |
| Focus control | Samsung Pro value set and read back; Camera2 metadata readback also tested |
| Zoom and pan | Real Tk mouse/drag/scroll tests, with viewport-bounded rendering |

USB timing measures only file transfer, excludes checksum time, uses no compression,
and may benefit from repeated-file caching. It does not establish the negotiated
USB generation or full capture cadence. The GUI offers USB, Wi-Fi and automatic USB-first selection. It fixes the
chosen connection for each camera job; it does not switch mid-capture or mid-transfer.
The new direct-connection focus sweep still needs a clear-sky comparison.

The optional Camera2 companion reports a maximum exposure of **0.1 s** on this
S10e firmware. Samsung Pro was verified at **10 s**. These are different capture
paths; the app rejects unsupported exposure requests instead of silently shortening them.

## Try the preview

1. Download or clone the repository onto the drive where images and results should live.
2. Install **64-bit Python 3.13 with Tkinter**, then install the dependencies:

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r .\AstroCam-Stack\requirements.txt
   ```

3. Double-click **From-Here-to-Stars.cmd**. The launcher prefers the project `.venv`.
4. You can inspect the viewer without connecting a phone: click **Åbn …** (Open)
   above the picture and choose `docs/images/example-stack.jpg`. Use the wheel
   to zoom, drag to move, **100 %** for individual pixels and **Tilpas** to fit.
5. For capture, download the Windows package from the official
   [scrcpy project](https://github.com/Genymobile/scrcpy). Keep `adb.exe` and its
   DLLs together. In **Forbindelse …** (Connection), use **Vælg adb.exe** to locate it.
6. Choose camera **Samsung Pro**. For USB, connect a data cable, enable/approve
   USB debugging and click **Find og brug USB**. For Wi-Fi, choose transport
   **Wi-Fi** and follow the [pairing instructions](android/README.md).
   Enable RAW in Samsung Pro, set ISO/shutter on the phone and match the panel
   fields before capturing. **Automatisk (USB først)** prefers USB at job start.

The Samsung Pro path does not require our Android companion APK. The optional
Camera2 path requires a locally built companion; source and Windows build
instructions are in [android/README.md](android/README.md). No APK, EXE installer,
ADB binary, dependencies or signing keys are shipped in this preview.

Images, logs and temporary processing files stay under the project's `runtime`
directory. For the development setup the complete workspace is on F:.
See [control/README.md](control/README.md) for focus, API and legacy Phone Link details.

## Stack an existing RAW series

Choose **Fuld RAW-stack …** in the panel, or use a local folder containing DNGs:

```powershell
python .\AstroCam-Stack\astrocam_stack.py --input "D:\AstroCam\session"
```

The v0.4 pipeline compares quality-weighted MAD and Winsorized integration.
It saves linear float32 TIFF masters separately from stretched viewing images.
See [the stacking guide](AstroCam-Stack/LAES-MIG-v0.4.txt).

Dark/flat calibration is planned. Display cleanup is not sensor calibration;
background removal can suppress faint diffuse structures. Keep the original RAWs
and linear master for measurements. Neither integration method is universally best.

## Where we want to go

Keep **one desktop GUI** with camera backends that report their actual capabilities.
The S10e is our reference phone, not a permanent product restriction. A future
baseline should work with processed images, with RAW/manual controls added where
supported. A missing feature should not make the entire phone unusable.

Next priorities are broader Android testing, connection recovery, image-quality
feedback and clear-sky focus/stacking validation. Later goals include Raspberry Pi
processing, target finding, mount control and tracking through cloud gaps.

An iPhone companion would use AVFoundation and the shared protocol. iOS work is
planned and welcomes contributors with Apple development/testing access. No
recurring Apple developer membership is currently funded; App Store/TestFlight
distribution needs an agreed funding/publishing arrangement. This does not block
the Windows/Android preview. ProRAW and Bayer RAW must be treated as different data.

## Help us test and shape it

Feedback, connection reports, camera-capability measurements, documentation and
interface translations are useful now. Please include your phone model, OS,
connection and the exact step that failed when opening an issue. We are especially
interested in Android/iOS camera developers and people who can test on other phones.
See [CONTRIBUTING.md](CONTRIBUTING.md). No payment or commitment is required to give feedback.

## Validation

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -p "test_*.py"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tests\test_capture_connection.ps1
```

Tests use synthetic images and simulated devices; they do not trigger the phone.
Hardware results above refer to the reference device and are not broad compatibility
claims. Second-PC portability and the new direct focus sweep remain unverified.

## Source and license

From Here to Stars started as AstroCam; earlier scripts retain their AstroCam names.
This repository publishes development source and selected demonstration images.
Personal captures, location metadata, runtime settings, tokens, dependencies and
signing keys are excluded. A software license has not yet been selected; public
source access should not be read as an open-source license grant.
