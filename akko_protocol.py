"""Pure-Python Linux HID backend for Akko 3068S ABNT2 (yc500_3068s_abnt2_dm).

Uses Linux /dev/hidraw* feature reports directly via fcntl.ioctl (zero external
HID dependencies). Protocol constants and packet layouts were extracted from
Akko Cloud Driver 370.1.54 (class chain: nrr -> bQe -> CZe -> PI -> nI -> WD -> jD -> hD).
"""

from __future__ import annotations

import errno
import fcntl
import glob
import os
import struct
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

from layout_3068s_abnt2 import (
    DISPLAY_NAME,
    EXPECTED_MODEL_ID,
    HID_USAGE,
    HID_USAGE_PAGE,
    MODEL_NAME,
    REPORT_LENGTH,
    USB_PID,
    USB_VID,
)

# Linux ioctl helpers (include/uapi/asm-generic/ioctl.h)
_IOC_WRITE = 1
_IOC_READ = 2


def _ioc(direction: int, ioc_type: int, nr: int, size: int) -> int:
    return (direction << 30) | (size << 16) | (ioc_type << 8) | nr


def HIDIOCSFEATURE(length: int) -> int:
    return _ioc(_IOC_WRITE | _IOC_READ, ord("H"), 0x06, length)


def HIDIOCGFEATURE(length: int) -> int:
    return _ioc(_IOC_WRITE | _IOC_READ, ord("H"), 0x07, length)


# Supported Royuan / Akko USB IDs (vendor 0x3151)
SUPPORTED_DEVICES = [
    (USB_VID, USB_PID, DISPLAY_NAME, MODEL_NAME),
]

# Command IDs for yc500 / yc3121 (hD / jD / PI / CZe)
CMD_SET_RESET = 0x02          # 2
CMD_SET_REPORT = 0x04         # 4
CMD_SET_PROFILE = 0x05        # 5
CMD_SET_KBOPTION = 0x06       # 6
CMD_SET_LEDPARAM = 0x07       # 7
CMD_SET_SLEDPARAM = 0x08      # 8
CMD_SET_KEYMATRIX = 0x09      # 9
CMD_SET_MACRO = 0x0B          # 11
CMD_SET_USERPIC = 0x0C        # 12
CMD_SET_DEBOUNCE = 0x11       # 17
CMD_SET_SLEEPTIME = 0x12      # 18
CMD_SET_KEYMATRIX_SIMPLE = 0x13  # 19
CMD_SET_USERPIC_SIMPLE = 0x14    # 20
CMD_SET_FN_SIMPLE = 0x15      # 21

CMD_GET_REV = 0x80            # 128
CMD_GET_BATTERY = 0x83        # 131
CMD_GET_REPORT = 0x84         # 132
CMD_GET_PROFILE = 0x85        # 133
CMD_GET_KBOPTION = 0x86       # 134
CMD_GET_LEDPARAM = 0x87       # 135
CMD_GET_SLEDPARAM = 0x88      # 136
CMD_GET_KEYMATRIX = 0x89      # 137
CMD_GET_USERPIC = 0x8C        # 140
CMD_GET_INFOR = 0x8F          # 143
CMD_GET_DEBOUNCE = 0x91       # 145
CMD_GET_FN = 0x90             # 144
CMD_GET_SLEEPTIME = 0x92      # 146
CMD_GET_KEYMATRIX_SIMPLE = 0x93  # 147
CMD_GET_FN_SIMPLE = 0x95      # 149

# CheckSumType enum (proto.driver.CheckSumType)
CHECKSUM_BIT7 = 0
CHECKSUM_BIT8 = 1
CHECKSUM_NONE = 2

# bQe overrides (NOT jD's 6/7!)
DAZZLE_VALUE = 7
NORMAL_VALUE = 8
MAX_SPEED = 5
MAX_BRIGHTNESS = 4

COMMON_COLORS = [
    ("Red", 0xFF0000),
    ("Green", 0x00FF00),
    ("Blue", 0x0000FF),
    ("Orange", 0xFF5500),
    ("Purple", 0x7700FF),
    ("Yellow", 0xFFFF00),
    ("White", 0xFFFFFF),
]

LIGHT_MODES = [
    # (mode_id, internal_name, display_name, has_speed, has_color, options)
    (0, "LightOff", "Off", False, False, []),
    (1, "LightAlwaysOn", "Static (Always On)", False, True, []),
    (2, "LightBreath", "Breathing", True, True, []),
    (3, "LightNeon", "Neon (Color Cycle)", True, False, []),
    (4, "LightWave", "Wave", True, True, [("Right", 0), ("Left", 1), ("Down", 2), ("Up", 3)]),
    (5, "LightRipple", "Ripple", True, True, []),
    (6, "LightRaindrop", "Raindrop", True, True, []),
    (7, "LightSnake", "Snake", True, True, [("Z-Path", 0), ("Return", 1)]),
    (8, "LightPressAction", "Reactive (Key Press)", True, True, []),
    (9, "LightConverage", "Convergence", True, True, []),
    (10, "LightSineWave", "Sine Wave", True, True, []),
    (11, "LightKaleidoscope", "Kaleidoscope", True, True, [("Outward", 0), ("Inward", 1)]),
    (12, "LightLineWave", "Line Wave", True, True, [("Right", 0), ("Left", 1)]),
    (13, "LightUserPicture", "Custom Per-Key", False, False, [("Slot 1", 0), ("Slot 2", 1), ("Slot 3", 2), ("Slot 4", 3), ("Slot 5", 4)]),
    (14, "LightLaser", "Laser", True, True, []),
    (15, "LightCircleWave", "Circle Wave", True, True, [("Anti-Clockwise", 0), ("Clockwise", 1)]),
    (16, "LightDazzing", "Dazzling", True, True, []),
    (17, "LightRainDown", "Rain Down", True, True, []),
    (18, "LightMeteor", "Meteor", True, True, []),
    (19, "LightPressActionOff", "Reactive Off", True, True, []),
    (23, "LightTrain", "Train", True, True, []),
    (24, "LightFireWorks", "Fireworks", True, True, [("Right", 0), ("Left", 1)]),
]

LIGHT_MODE_BY_ID = {m[0]: m for m in LIGHT_MODES}
LIGHT_MODE_BY_NAME = {m[1]: m for m in LIGHT_MODES}

POLLING_RATES = [
    (1000, 1),
    (500, 2),
    (250, 4),
    (125, 8),
]
POLLING_VALUE_TO_HZ = {v: hz for hz, v in POLLING_RATES}
POLLING_HZ_TO_VALUE = {hz: v for hz, v in POLLING_RATES}


@dataclass
class DetectedDevice:
    path: str
    vid: int
    pid: int
    name: str
    model: str
    accessible: bool
    error: str = ""


@dataclass
class LightSettings:
    mode_id: int = 1
    brightness: int = 4       # 0..4
    speed: int = 3            # 0..5 (UI scale; wire is MAX_SPEED - speed)
    option: int = 0           # direction / slot nibble
    dazzle: bool = False      # rainbow mode
    rgb: int = 0xFF5500       # 0xRRGGBB


@dataclass
class KeyboardOptions:
    win_key_lock: bool = False
    is_mac: bool = False
    swap_wasd_arrows: bool = False
    led_off: bool = False
    side_led_off: bool = False
    keyboard_mode: bool = False
    keyboard_lock: bool = False
    fn_key_matrix: bool = False
    power_save: bool = False


@dataclass
class SleepSettings:
    bt_sleep_sec: int = 120
    rf24_sleep_sec: int = 120
    bt_deep_sec: int = 1680
    rf24_deep_sec: int = 1680


@dataclass
class KeyboardState:
    device_id: Optional[int] = None
    firmware: Optional[int] = None
    profile: int = 0
    polling_hz: int = 1000
    debounce_ms: int = 10
    light: LightSettings = field(default_factory=LightSettings)
    options: KeyboardOptions = field(default_factory=KeyboardOptions)
    sleep: SleepSettings = field(default_factory=SleepSettings)


def apply_checksum(buf: bytearray, checksum_type: int) -> None:
    """Apply Royuan packet checksum in place (64-byte payload)."""
    if checksum_type == CHECKSUM_BIT7:
        s = sum(buf[0:7]) & 0xFF
        buf[7] = (255 - s) & 0xFF
    elif checksum_type == CHECKSUM_BIT8:
        s = sum(buf[0:8]) & 0xFF
        buf[8] = (255 - s) & 0xFF
    elif checksum_type == CHECKSUM_NONE:
        return
    else:
        raise ValueError(f"Unknown checksum type: {checksum_type}")


def _descriptor_has_vendor_feature(desc: bytes) -> bool:
    """Return True if HID report descriptor contains Usage Page 0xFFFF, Usage 0x02, Feature report."""
    # Exact descriptor observed on Akko 3068S ABNT2 (hidraw8 / input2):
    # 06 ff ff 09 02 a1 01 09 02 15 80 25 7f 95 40 75 08 b1 02 c0
    return (
        b"\x06\xff\xff" in desc
        and b"\x09\x02" in desc
        and b"\xb1\x02" in desc
    )


def find_devices() -> list[DetectedDevice]:
    """Scan /sys/class/hidraw/ for supported Akko vendor HID interfaces."""
    results: list[DetectedDevice] = []
    for sys_path in sorted(glob.glob("/sys/class/hidraw/hidraw*")):
        uevent_path = os.path.join(sys_path, "device", "uevent")
        desc_path = os.path.join(sys_path, "device", "report_descriptor")
        try:
            with open(uevent_path, "r", encoding="utf-8", errors="ignore") as f:
                uevent = f.read()
        except OSError:
            continue

        matched = None
        for vid, pid, name, model in SUPPORTED_DEVICES:
            needle = f"{vid:08X}:{pid:08X}"
            if needle.lower() in uevent.lower():
                matched = (vid, pid, name, model)
                break
        if matched is None:
            continue

        try:
            with open(desc_path, "rb") as f:
                desc = f.read()
        except OSError:
            continue

        if not _descriptor_has_vendor_feature(desc):
            continue

        dev_path = f"/dev/{os.path.basename(sys_path)}"
        accessible = True
        err = ""
        try:
            fd = os.open(dev_path, os.O_RDWR)
            os.close(fd)
        except OSError as exc:
            accessible = False
            err = exc.strerror or str(exc)

        results.append(
            DetectedDevice(
                path=dev_path,
                vid=matched[0],
                pid=matched[1],
                name=matched[2],
                model=matched[3],
                accessible=accessible,
                error=err,
            )
        )
    return results


class AkkoKeyboard:
    """Communicates with an Akko 3068S ABNT2 over /dev/hidraw* feature reports."""

    def __init__(
        self,
        dev_path: Optional[str] = None,
        mock: bool = False,
        logger: Optional[Callable[[str], None]] = None,
        allow_unknown_model: bool = False,
    ) -> None:
        self.dev_path = dev_path
        self.mock = mock
        self.allow_unknown_model = allow_unknown_model
        self.device_id: Optional[int] = None
        self._fd: Optional[int] = None
        self._logger = logger
        self._mock_state = KeyboardState(device_id=EXPECTED_MODEL_ID, firmware=0x0100)
        self.current_profile = 0

    def _log(self, msg: str) -> None:
        if self._logger:
            self._logger(msg)

    @property
    def is_connected(self) -> bool:
        return self.mock or self._fd is not None

    def open(self) -> None:
        if self.mock:
            self._log("Connected in DEMO mode (no hardware writes).")
            return
        if not self.dev_path:
            devs = find_devices()
            if not devs:
                raise FileNotFoundError("No Akko 3068S ABNT2 (3151:4010) vendor HID interface found.")
            if not devs[0].accessible:
                raise PermissionError(
                    f"Cannot open {devs[0].path}: {devs[0].error}. "
                    "Install 70-akko-keyboard.rules and reconnect the keyboard."
                )
            self.dev_path = devs[0].path
        self._fd = os.open(self.dev_path, os.O_RDWR)
        self._log(f"Opened {self.dev_path}")
        self.device_id = self.get_device_id()
        if not self.allow_unknown_model and self.device_id != EXPECTED_MODEL_ID:
            dev_id = self.device_id
            self.close()
            raise RuntimeError(
                f"Unsupported 3151:4010 keyboard (Model ID {dev_id}, expected {EXPECTED_MODEL_ID} "
                "for Akko 3068S ABNT2). Pass --force to override at your own risk."
            )

    def close(self) -> None:
        if self._fd is not None:
            try:
                os.close(self._fd)
            finally:
                self._fd = None
            self._log("Closed device.")

    def __enter__(self) -> "AkkoKeyboard":
        self.open()
        return self

    def __exit__(self, *args) -> None:
        self.close()

    def write_feature(
        self,
        payload: bytes | bytearray,
        checksum_type: int = CHECKSUM_BIT7,
        delay_ms: int = 20,
    ) -> None:
        buf = bytearray(REPORT_LENGTH)
        n = min(len(payload), REPORT_LENGTH)
        buf[:n] = payload[:n]
        apply_checksum(buf, checksum_type)
        hex_preview = buf[:16].hex(" ")
        self._log(f"TX (cs={checksum_type}): {hex_preview} ...")

        if self.mock:
            return
        if self._fd is None:
            raise RuntimeError("Device is not open.")

        report = bytearray(REPORT_LENGTH + 1)
        report[0] = 0x00  # Report ID 0
        report[1:] = buf
        fcntl.ioctl(self._fd, HIDIOCSFEATURE(len(report)), report, True)
        if delay_ms > 0:
            time.sleep(delay_ms / 1000.0)

    def read_feature(self, delay_ms: int = 20) -> bytes:
        if delay_ms > 0:
            time.sleep(delay_ms / 1000.0)
        if self.mock:
            return bytes(REPORT_LENGTH)
        if self._fd is None:
            raise RuntimeError("Device is not open.")

        report = bytearray(REPORT_LENGTH + 1)
        report[0] = 0x00
        fcntl.ioctl(self._fd, HIDIOCGFEATURE(len(report)), report, True)
        data = bytes(report[1:])
        self._log(f"RX: {data[:16].hex(' ')} ...")
        return data

    def query(
        self,
        cmd_bytes: bytes | bytearray,
        checksum_type: int = CHECKSUM_BIT7,
        delay_ms: int = 25,
    ) -> bytes:
        self.write_feature(cmd_bytes, checksum_type=checksum_type, delay_ms=delay_ms)
        return self.read_feature(delay_ms=10)

    # --- High-level protocol methods ---

    def get_device_id(self) -> int:
        if self.mock:
            return EXPECTED_MODEL_ID
        rx = self.query(bytes([CMD_GET_INFOR]), CHECKSUM_BIT7)
        return struct.unpack_from("<I", rx, 1)[0]

    def get_firmware_version(self) -> Optional[int]:
        if self.mock:
            return self._mock_state.firmware
        rx = self.query(bytes([CMD_GET_REV]), CHECKSUM_BIT7)
        return struct.unpack_from("<H", rx, 1)[0]

    def get_profile(self) -> int:
        if self.mock:
            return self._mock_state.profile
        rx = self.query(bytes([CMD_GET_PROFILE]), CHECKSUM_BIT7)
        self.current_profile = int(rx[1])
        return self.current_profile

    def set_profile(self, profile: int) -> None:
        profile = max(0, min(3, int(profile)))
        if self.mock:
            self._mock_state.profile = profile
            self.current_profile = profile
            return
        self.write_feature(bytes([CMD_SET_PROFILE, profile]), CHECKSUM_BIT7)
        self.current_profile = profile

    def get_report_rate(self) -> int:
        if self.mock:
            return self._mock_state.polling_hz
        rx = self.query(bytes([CMD_GET_REPORT, self.current_profile]), CHECKSUM_BIT7)
        return POLLING_VALUE_TO_HZ.get(rx[2], 1000)

    def set_report_rate(self, hz: int) -> None:
        val = POLLING_HZ_TO_VALUE.get(hz)
        if val is None:
            raise ValueError(f"Unsupported polling rate: {hz} Hz")
        if self.mock:
            self._mock_state.polling_hz = hz
            return
        self.write_feature(
            bytes([CMD_SET_REPORT, self.current_profile, val]),
            CHECKSUM_BIT7,
            delay_ms=100,
        )

    def get_debounce(self) -> int:
        if self.mock:
            return self._mock_state.debounce_ms
        rx = self.query(bytes([CMD_GET_DEBOUNCE]), CHECKSUM_BIT7)
        return int(rx[2])

    def set_debounce(self, ms: int) -> None:
        # Clamp minimum to 1 ms: Akko 3068S ABNT2 FW 0x0502 wraps/breaks at 0 ms.
        ms = max(1, min(50, int(ms)))
        if self.mock:
            self._mock_state.debounce_ms = ms
            return
        self.write_feature(bytes([CMD_SET_DEBOUNCE, 0, ms]), CHECKSUM_BIT7)

    def get_sleep_time(self) -> SleepSettings:
        if self.mock:
            return SleepSettings(**self._mock_state.sleep.__dict__)
        rx = self.query(bytes([CMD_GET_SLEEPTIME]), CHECKSUM_BIT7)
        bt = (rx[2] << 8) | rx[1]
        rf24 = (rx[4] << 8) | rx[3]
        bt_deep = (rx[6] << 8) | rx[5]
        rf24_deep = (rx[8] << 8) | rx[7]
        return SleepSettings(
            bt_sleep_sec=bt,
            rf24_sleep_sec=rf24,
            bt_deep_sec=bt_deep,
            rf24_deep_sec=rf24_deep,
        )

    def set_sleep_time(self, sleep: SleepSettings) -> None:
        if self.mock:
            self._mock_state.sleep = SleepSettings(**sleep.__dict__)
            return
        buf = bytearray(REPORT_LENGTH)
        buf[0] = CMD_SET_SLEEPTIME
        struct.pack_into(
            "<HHHH",
            buf,
            8,
            max(0, min(65535, sleep.bt_sleep_sec)),
            max(0, min(65535, sleep.rf24_sleep_sec)),
            max(0, min(65535, sleep.bt_deep_sec)),
            max(0, min(65535, sleep.rf24_deep_sec)),
        )
        self.write_feature(buf, CHECKSUM_BIT7)

    def get_keyboard_option(self) -> KeyboardOptions:
        if self.mock:
            return KeyboardOptions(**self._mock_state.options.__dict__)
        rx = self.query(bytes([CMD_GET_KBOPTION, self.current_profile]), CHECKSUM_BIT7)
        b2, b3, b4 = rx[2], rx[3], rx[4]
        return KeyboardOptions(
            win_key_lock=bool(b2 & 0x01),
            is_mac=bool(b2 & 0x02),
            swap_wasd_arrows=bool(b2 & 0x08),
            led_off=bool(b2 & 0x10),
            side_led_off=bool(b2 & 0x20),
            keyboard_mode=bool(b2 & 0x40),
            keyboard_lock=bool(b2 & 0x80),
            fn_key_matrix=bool(b3 & 0x01),
            power_save=bool(b4),
        )

    def set_keyboard_option(self, opts: KeyboardOptions) -> None:
        if self.mock:
            self._mock_state.options = KeyboardOptions(**opts.__dict__)
            return
        b2 = (
            (1 if opts.win_key_lock else 0)
            | ((1 if opts.is_mac else 0) << 2)
            | ((1 if opts.swap_wasd_arrows else 0) << 3)
            | ((1 if opts.led_off else 0) << 4)
            | ((1 if opts.side_led_off else 0) << 5)
            | ((1 if opts.keyboard_mode else 0) << 6)
            | ((1 if opts.keyboard_lock else 0) << 7)
        )
        b3 = 1 if opts.fn_key_matrix else 0
        b4 = 1 if opts.power_save else 0
        self.write_feature(
            bytes([CMD_SET_KBOPTION, self.current_profile, b2, b3, b4]),
            CHECKSUM_BIT7,
        )

    def get_light_setting(self) -> LightSettings:
        if self.mock:
            return LightSettings(**self._mock_state.light.__dict__)
        rx = self.query(bytes([CMD_GET_LEDPARAM]), CHECKSUM_BIT7)
        mode_id = int(rx[1])
        speed = max(0, min(MAX_SPEED, MAX_SPEED - int(rx[2])))
        brightness = max(0, min(MAX_BRIGHTNESS, int(rx[3])))
        opt_byte = int(rx[4])
        option = (opt_byte >> 4) & 0x0F
        color_flag = opt_byte & 0x0F
        rgb = (rx[5] << 16) | (rx[6] << 8) | rx[7]
        if rgb == 16449530:  # 0xFAFBFA -> pure white quirk
            rgb = 0xFFFFFF
        dazzle = color_flag == DAZZLE_VALUE
        if color_flag not in (DAZZLE_VALUE, NORMAL_VALUE) and color_flag < len(COMMON_COLORS):
            rgb = COMMON_COLORS[color_flag][1]
        return LightSettings(
            mode_id=mode_id,
            brightness=brightness,
            speed=speed,
            option=option,
            dazzle=dazzle,
            rgb=rgb,
        )

    def set_light_setting(self, light: LightSettings) -> None:
        if self.mock:
            self._mock_state.light = LightSettings(**light.__dict__)
            return
        buf = bytearray(REPORT_LENGTH)
        buf[0] = CMD_SET_LEDPARAM
        buf[1] = light.mode_id & 0xFF
        speed = max(0, min(MAX_SPEED, int(light.speed)))
        buf[2] = MAX_SPEED - speed
        buf[3] = max(0, min(MAX_BRIGHTNESS, int(light.brightness)))

        color_flag = DAZZLE_VALUE if light.dazzle else NORMAL_VALUE
        if light.mode_id == 0:
            buf[4] = 0
        elif light.mode_id == 13:  # LightUserPicture
            buf[4] = (light.option & 0x0F) << 4
        else:
            buf[4] = ((light.option & 0x0F) << 4) | color_flag

        rgb = light.rgb & 0xFFFFFF
        if rgb == 0xFFFFFF:
            rgb = 16449530  # Official Akko driver white quirk
        if light.mode_id == 13:
            buf[5], buf[6], buf[7] = 0, 200, 200
        else:
            buf[5] = (rgb >> 16) & 0xFF
            buf[6] = (rgb >> 8) & 0xFF
            buf[7] = rgb & 0xFF

        # Note: PI.setLightSetting explicitly uses CheckSumType.BIT8 (1)!
        self.write_feature(buf, CHECKSUM_BIT8, delay_ms=100)

    def get_key_matrix(self, profile: Optional[int] = None) -> bytes:
        """Read the 128-slot (512-byte) main key matrix via CMD_GET_KEYMATRIX (0x89)."""
        prof = self.current_profile if profile is None else profile
        if self.mock:
            from layout_3068s_abnt2 import DEFAULT_MATRIX
            return bytes(DEFAULT_MATRIX)
        data = bytearray()
        for page in range(8):
            rx = self.query(bytes([CMD_GET_KEYMATRIX, prof & 0xFF, page]), CHECKSUM_BIT7, delay_ms=10)
            data.extend(rx)
        return bytes(data)

    def get_fn_matrix(self, layer: int = 0) -> bytes:
        """Read the 128-slot (512-byte) Fn layer matrix via CMD_GET_FN (0x90)."""
        if self.mock:
            from layout_3068s_abnt2 import DEFAULT_FN_MATRIX
            return bytes(DEFAULT_FN_MATRIX)
        data = bytearray()
        for page in range(8):
            rx = self.query(bytes([CMD_GET_FN, layer & 0xFF, page]), CHECKSUM_BIT7, delay_ms=10)
            data.extend(rx)
        return bytes(data)

    def set_key_simple(self, slot: int, key_bytes: tuple[int, int, int, int], profile: Optional[int] = None) -> None:
        """Remap a single key on the main layer using FEA_CMD_SET_KEYMATRIX_SIMPLE (0x13)."""
        prof = self.current_profile if profile is None else profile
        buf = bytearray(REPORT_LENGTH)
        buf[0] = CMD_SET_KEYMATRIX_SIMPLE
        buf[1] = prof & 0xFF
        buf[2] = slot & 0xFF
        buf[8:12] = bytes(key_bytes)
        self._log(f"Remap slot {slot} (profile {prof}) -> {key_bytes}")
        if self.mock:
            return
        self.write_feature(buf, CHECKSUM_BIT7, delay_ms=40)

    def set_fn_key_simple(self, slot: int, key_bytes: tuple[int, int, int, int], layer: int = 0) -> None:
        """Remap a single key on the Fn layer using FEA_CMD_SET_FN_SIMPLE (0x15)."""
        buf = bytearray(REPORT_LENGTH)
        buf[0] = CMD_SET_FN_SIMPLE
        buf[1] = layer & 0xFF
        buf[2] = slot & 0xFF
        buf[8:12] = bytes(key_bytes)
        self._log(f"Remap Fn slot {slot} (layer {layer}) -> {key_bytes}")
        if self.mock:
            return
        self.write_feature(buf, CHECKSUM_BIT7, delay_ms=40)

    def reset_keyboard(self) -> None:
        """Factory reset keyboard via FEA_CMD_SET_RESERT (0x02)."""
        if self.mock:
            self._mock_state = KeyboardState(firmware=0x0100)
            return
        self.write_feature(bytes([CMD_SET_RESET]), CHECKSUM_BIT7, delay_ms=200)

    def read_all(self) -> KeyboardState:
        """Query all supported settings from the keyboard."""
        state = KeyboardState()
        state.device_id = self.get_device_id()
        state.firmware = self.get_firmware_version()
        state.profile = self.get_profile()
        state.polling_hz = self.get_report_rate()
        state.debounce_ms = self.get_debounce()
        state.light = self.get_light_setting()
        state.options = self.get_keyboard_option()
        state.sleep = self.get_sleep_time()
        return state


def format_udev_error_help() -> str:
    return (
        "Permission denied opening /dev/hidraw*.\n"
        "Install the included udev rule:\n"
        "  sudo cp 70-akko-keyboard.rules /etc/udev/rules.d/\n"
        "  sudo udevadm control --reload-rules\n"
        "  sudo udevadm trigger --subsystem-match=hidraw\n"
        "Then unplug and replug your keyboard."
    )
