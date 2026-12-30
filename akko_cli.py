#!/usr/bin/env python3
"""Command-line interface for Akko 3068S ABNT2 (3151:4010) on Linux."""

from __future__ import annotations

import argparse
import sys

from akko_protocol import (
    CHECKSUM_BIT7,
    CHECKSUM_BIT8,
    CHECKSUM_NONE,
    LIGHT_MODE_BY_ID,
    LIGHT_MODES,
    AkkoKeyboard,
    LightSettings,
    find_devices,
)


def parse_color(val: str) -> int:
    s = val.strip().lstrip("#")
    if s.lower().startswith("0x"):
        s = s[2:]
    return int(s, 16) & 0xFFFFFF


def main() -> int:
    parser = argparse.ArgumentParser(description="Akko 3068S ABNT2 Linux Driver CLI")
    parser.add_argument("--device", help="Explicit /dev/hidrawX path")
    parser.add_argument("--mock", action="store_true", help="Run in demo mode without hardware")
    parser.add_argument("--force", action="store_true", help="Skip Akko 3068S ABNT2 model ID safety check")
    parser.add_argument("-v", "--verbose", action="store_true", help="Log raw HID packets")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("detect", help="List detected Akko keyboards")
    sub.add_parser("info", help="Read firmware, profile, lighting, and settings")
    sub.add_parser("modes", help="List supported lighting modes")

    p_light = sub.add_parser("set-light", help="Set keyboard lighting")
    p_light.add_argument("--mode", type=int, required=True, help="Mode ID (see 'modes')")
    p_light.add_argument("--brightness", type=int, default=4, help="0..4")
    p_light.add_argument("--speed", type=int, default=3, help="0..5")
    p_light.add_argument("--color", type=str, default="ff5500", help="Hex RGB, e.g. ff5500")
    p_light.add_argument("--dazzle", action="store_true", help="Enable rainbow/dazzle color")
    p_light.add_argument("--option", type=int, default=0, help="Direction/slot index")

    p_poll = sub.add_parser("set-polling", help="Set USB polling rate (Hz)")
    p_poll.add_argument("hz", type=int, choices=[125, 250, 500, 1000])

    p_deb = sub.add_parser("set-debounce", help="Set debounce time (ms)")
    p_deb.add_argument("ms", type=int)

    p_raw = sub.add_parser("raw", help="Send raw hex feature command and read response")
    p_raw.add_argument("hex_bytes", help="Space-separated or continuous hex bytes")
    p_raw.add_argument("--checksum", choices=["bit7", "bit8", "none"], default="bit7")

    args = parser.parse_args()

    if args.cmd == "detect":
        devs = find_devices()
        if not devs:
            print("No supported Akko keyboard found.")
            return 1
        for d in devs:
            status = "OK" if d.accessible else f"NO ACCESS ({d.error})"
            print(f"{d.path}  {d.vid:04x}:{d.pid:04x}  {d.name} ({d.model})  [{status}]")
        return 0

    if args.cmd == "modes":
        for mode_id, internal, label, has_speed, has_color, options in LIGHT_MODES:
            opt_str = ", ".join(f"{o[1]}={o[0]}" for o in options) if options else "-"
            print(f"{mode_id:2d}  {label:<24} speed={'Y' if has_speed else 'N'} color={'Y' if has_color else 'N'} options=[{opt_str}]")
        return 0

    logger = (lambda m: print(f"[HID] {m}")) if args.verbose else None
    with AkkoKeyboard(dev_path=args.device, mock=args.mock, logger=logger, allow_unknown_model=args.force) as kb:
        if args.cmd == "info":
            st = kb.read_all()
            mode_name = LIGHT_MODE_BY_ID.get(st.light.mode_id, (0, "", f"Unknown ({st.light.mode_id})"))[2]
            print(f"Model ID   : {st.device_id}" if st.device_id is not None else "Model ID   : ?")
            print(f"Firmware   : 0x{st.firmware:04X}" if st.firmware is not None else "Firmware   : ?")
            print(f"Profile    : {st.profile + 1}")
            print(f"Polling    : {st.polling_hz} Hz")
            print(f"Debounce   : {st.debounce_ms} ms")
            print(f"Lighting   : {mode_name} (id={st.light.mode_id}), brightness={st.light.brightness}/4, speed={st.light.speed}/5, color=#{st.light.rgb:06X}, dazzle={st.light.dazzle}, option={st.light.option}")
            print(f"Options    : win_lock={st.options.win_key_lock}, mac={st.options.is_mac}, swap_wasd={st.options.swap_wasd_arrows}, led_off={st.options.led_off}, power_save={st.options.power_save}")
            print(f"Sleep (s)  : BT={st.sleep.bt_sleep_sec}/{st.sleep.bt_deep_sec}, 2.4G={st.sleep.rf24_sleep_sec}/{st.sleep.rf24_deep_sec}")
        elif args.cmd == "set-light":
            kb.set_light_setting(
                LightSettings(
                    mode_id=args.mode,
                    brightness=args.brightness,
                    speed=args.speed,
                    rgb=parse_color(args.color),
                    dazzle=args.dazzle,
                    option=args.option,
                )
            )
            print("Lighting updated.")
        elif args.cmd == "set-polling":
            kb.set_report_rate(args.hz)
            print(f"Polling rate set to {args.hz} Hz.")
        elif args.cmd == "set-debounce":
            kb.set_debounce(args.ms)
            print(f"Debounce set to {args.ms} ms.")
        elif args.cmd == "raw":
            raw_bytes = bytes.fromhex(args.hex_bytes.replace(" ", ""))
            cs = {"bit7": CHECKSUM_BIT7, "bit8": CHECKSUM_BIT8, "none": CHECKSUM_NONE}[args.checksum]
            rx = kb.query(raw_bytes, checksum_type=cs)
            print(rx.hex(" "))

    return 0


if __name__ == "__main__":
    sys.exit(main())
