# Help develop From Here to Stars

This is an early, working S10e/Windows astrophotography project. The goal is one
familiar desktop interface with separate camera backends for different phones.
The current adapters still expect an S10e; do not assume another model is supported.

## Useful help now

- Try the viewer and report confusing controls or setup steps.
- Report S10e connection and capture behavior, including firmware/Android version.
- Help design and test capability-based Android support before lifting device guards.
- Help with an iOS AVFoundation companion and Apple-device testing.
- Improve documentation or translate the Danish interface.
- Test star alignment, frame quality and focus measurements on real recorded data.

Open an [issue](https://github.com/3dDragonfly/from-here-to-stars/issues/new)
with what you tried, what you expected and what happened. Include the phone model,
OS version, connection type and selected camera mode. Bluetooth capture and
multi-link failover are planned, not existing features.

Please inspect anything you share: `runtime` can contain personal images,
location metadata, device addresses and connection tokens. Do not attach an entire
runtime folder or a signing key. A small redacted error and reproduction steps
are usually more useful than a full capture collection.

## Technical direction

Keep capture behavior behind a common camera contract and separate it from the
USB/Wi-Fi/Bluetooth transport. Read capabilities per camera and keep requested
settings separate from actual capture metadata. Use one capture queue and stable
capture IDs; do not retry an uncertain shutter automatically. Preserve originals
and verify transferred files. A JPEG preview and a linear RAW master are different
products and must be labelled accordingly.

The existing Samsung screen-control profile must remain restricted to verified
models/layouts. A generic Camera2 backend should be validated on a second physical
model before relaxing the current guards. iPhone requires a separate companion;
ADB/Samsung UI automation is not an iOS interface.

## Testing

Use Python 3.13 and the requirements in `AstroCam-Stack/requirements.txt`.
Run the commands in the README. Tests simulate camera input; hardware verification
must be described separately with the model and connection used. Never add real
phone credentials, personal captures or generated build products to a change.

## iOS publishing and costs

There is no funded recurring Apple membership at present. Contributors interested
in iOS can discuss development access and a publishing/funding arrangement in an
issue. There is no donation link or paid-user commitment at this stage.

## License

A software license has not been chosen. Feedback and discussion are welcome;
please discuss substantial code contributions and licensing before submitting
work that would depend on redistribution rights.
