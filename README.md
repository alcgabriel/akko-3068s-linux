# akko-3068s-linux

> **Supported Hardware:** This project is built and tested **exclusively for the Akko 3068S ABNT2 (wired)** keyboard (`yc500_3068s_abnt2_dm`, USB `3151:4010`, Model ID `1510`, Firmware `0x0502`).

An unofficial, lightweight Linux HID driver and PyQt6 GUI for configuring the **Akko 3068S ABNT2** without Windows, Electron, Wine, or `hidapi`. Uses pure Python and Linux `/dev/hidraw*` feature reports directly.

> **Disclaimer:** This is an independent community project and is not affiliated with, endorsed by, or sponsored by Akko or Royuan. No proprietary vendor software or binaries are included in this repository. Use at your own risk.

## Features

- **Lighting**: 22 onboard backlight effects, brightness (`0–4`), speed (`0–5`), direction/slot options, rainbow (dazzle) mode, preset swatches, full color picker, and optional live-apply.
- **Interactive ABNT2 Keymap (70 keys)**: Visual keyboard diagram with **live onboard readback** and single-key remapping across:
  - **Main Layer** (`0x89` read / `0x13` write)
  - **Fn Layer 1 (Win)** (`0x90` read / `0x15` write, layer `0`)
  - **Fn Layer 2 (Mac/Alt)** (`0x90` read / `0x15` write, layer `1`)
- **Settings**: 4 onboard profiles, USB polling rate (`125 / 250 / 500 / 1000 Hz`), debounce time (`1–50 ms`), OS mode (Windows / macOS), Win key lock, WASD ↔ Arrow swap, and LED disable toggle.
- **Diagnostics**: Live TX/RX hex packet log and raw HID command sender.
- **Demo Mode (`--mock`)**: Explore the UI or test CLI commands without touching hardware.

## Important Safety Notes

1. **Shared USB VID:PID (`3151:4010`)**: Many Royuan-based keyboards (from Akko, Yunzii, and others) share `3151:4010` with different key matrices and firmware behaviors. To prevent accidentally remapping the wrong keys on another model, this driver queries `CMD_GET_INFOR` (`0x8F`) on connect and refuses to proceed unless the device reports **Model ID `1510`** (`yc500_3068s_abnt2_dm`). Pass `--force` only if you know what you are doing and accept the risk.
2. **Debounce minimum is `1 ms`**: On Akko 3068S ABNT2 Firmware `0x0502`, sending `0 ms` debounce triggers a firmware timer bug that requires holding keys for several seconds to register. Both the protocol backend and GUI enforce a minimum of `1 ms`.

## Hardware Profile

| Field | Value |
| --- | --- |
| Keyboard | **Akko 3068S ABNT2** (wired) |
| Internal Model Name | `yc500_3068s_abnt2_dm` |
| Model ID (`0x8F`) | `1510` (`0x05E6`) |
| Tested Firmware | `0x0502` |
| USB VID / PID | `0x3151` / `0x4010` |
| HID Interface | Usage Page `0xFFFF`, Usage `0x02` |
| Feature Report | 64-byte payload (65 bytes with Report ID `0x00`) |

## Prerequisites

- **Linux** with `/dev/hidraw*` support
- **Python 3.10+**
- **PyQt6** (required only for the GUI; the CLI has zero external dependencies)

Install PyQt6:

```bash
# Arch Linux
sudo pacman -S python-pyqt6

# Debian / Ubuntu
sudo apt install python3-pyqt6

# Fedora
sudo dnf install python3-qt6

# Or via pip
pip install PyQt6
```

## Setup (one-time udev rule)

Copy the udev rule so your desktop user can access the vendor HID interface without `sudo`:

```bash
sudo cp 70-akko-keyboard.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules && sudo udevadm trigger --subsystem-match=hidraw
```

The rule is intentionally numbered `70-*` so it runs **before** systemd's `73-seat-late.rules`, which applies `TAG+="uaccess"`. If you still get `Permission denied`, unplug and replug the keyboard once.

## Usage

### GUI

```bash
python3 akko_gui.py
```

Preview without hardware writes:

```bash
python3 akko_gui.py --mock
```

### CLI

```bash
python3 akko_cli.py detect
python3 akko_cli.py -v info
python3 akko_cli.py modes
python3 akko_cli.py set-light --mode 1 --brightness 4 --color ff5500
python3 akko_cli.py set-polling 1000
python3 akko_cli.py set-debounce 1
```

Both `akko_gui.py` and `akko_cli.py` accept `--device /dev/hidrawX`, `--mock`, and `--force` (to bypass the Model ID `1510` safety check).

## Protocol Summary

| Command | Set | Get | Checksum | Notes |
| --- | --- | --- | --- | --- |
| Firmware Version | — | `0x80` | BIT7 | UInt16LE at bytes `[1..2]` |
| Model / Device ID | — | `0x8F` | BIT7 | UInt32LE at bytes `[1..4]` (`1510` for 3068S ABNT2) |
| Factory Reset | `0x02` | — | BIT7 | Restores onboard defaults |
| Polling Rate | `0x04` | `0x84` | BIT7 | `1`=1000Hz, `2`=500Hz, `4`=250Hz, `8`=125Hz |
| Profile | `0x05` | `0x85` | BIT7 | Profile index `0..3` |
| Keyboard Option | `0x06` | `0x86` | BIT7 | Win lock, OS mode, WASD swap, LED off |
| Lighting Params | `0x07` | `0x87` | **BIT8** (set) | Mode, inverted speed (`5 - speed`), brightness (`0..4`), dazzle (`7`/`8`), RGB (`0xFFFFFF` → `0xFAFBFA`) |
| Read Main Matrix | — | `0x89` | BIT7 | 8 pages × 64 bytes (128 × 4-byte entries) |
| Read Fn Matrix | — | `0x90` | BIT7 | `layer` (`0`/`1`), 8 pages × 64 bytes |
| Debounce | `0x11` | `0x91` | BIT7 | Milliseconds at byte `2` (clamped to `1–50 ms`) |
| Remap Key (Main) | `0x13` | — | BIT7 | Single-slot remap (`buf[1]=profile`, `buf[2]=slot`, `buf[8..11]=code`) |
| Remap Key (Fn) | `0x15` | — | BIT7 | Single-slot Fn remap (`buf[1]=layer`, `buf[2]=slot`, `buf[8..11]=code`) |

Checksums:
- `BIT7`: `buf[7] = (255 - (sum(buf[0:7]) & 0xFF)) & 0xFF`
- `BIT8`: `buf[8] = (255 - (sum(buf[0:8]) & 0xFF)) & 0xFF`

## Files

- `layout_3068s_abnt2.py` — 70-key ABNT2 layout coordinates, default matrices, model ID constant, and HID keycode table
- `akko_protocol.py` — Pure-Python `/dev/hidraw*` HID backend
- `akko_gui.py` — PyQt6 desktop GUI
- `akko_cli.py` — Command-line interface
- `70-akko-keyboard.rules` — udev rule for non-root access to `3151:4010`

## License

[MIT License](LICENSE)
