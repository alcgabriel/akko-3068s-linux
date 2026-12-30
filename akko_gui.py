#!/usr/bin/env python3
"""PyQt6 Linux GUI for the Akko 3068S ABNT2 (yc500_3068s_abnt2_dm, 3151:4010)."""

from __future__ import annotations

import argparse
import sys
from typing import Optional

from PyQt6.QtCore import QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QFont, QPainter, QPen
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSlider,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from akko_protocol import (
    CHECKSUM_BIT7,
    CHECKSUM_BIT8,
    CHECKSUM_NONE,
    COMMON_COLORS,
    LIGHT_MODE_BY_ID,
    LIGHT_MODES,
    MAX_BRIGHTNESS,
    MAX_SPEED,
    POLLING_RATES,
    AkkoKeyboard,
    KeyboardOptions,
    LightSettings,
    SleepSettings,
    find_devices,
    format_udev_error_help,
)
from layout_3068s_abnt2 import DEFAULT_FN_MATRIX, DEFAULT_MATRIX, DISPLAY_NAME, HID_KEYCODES, LAYOUT_KEYS

# Fast lookup for decoding 4-byte matrix entries back into readable keycap labels
_CODE_TO_LABEL: dict[tuple[int, int, int, int], str] = {}
for _label, _tup in HID_KEYCODES:
    _CODE_TO_LABEL[_tup] = _label.replace("Media: ", "")

_MOD_NAMES = {
    0x01: "C", 0x02: "S", 0x04: "A", 0x08: "W",
    0x10: "RC", 0x20: "RS", 0x40: "RA", 0x80: "RW",
    224: "C", 225: "S", 226: "A", 227: "W",
    228: "RC", 229: "RS", 230: "RA", 231: "RW",
}


def decode_matrix_entry(entry: tuple[int, int, int, int]) -> str:
    if entry == (0, 0, 0, 0):
        return ""
    if entry in _CODE_TO_LABEL:
        return _CODE_TO_LABEL[entry][:8]
    b0, b1, b2, b3 = entry
    if b0 == 0 and b1 != 0 and b2 != 0 and b3 == 0:
        base = _CODE_TO_LABEL.get((0, 0, b2, 0), f"0x{b2:02X}")
        mod = _MOD_NAMES.get(b1, f"M{b1:02X}")
        return f"{mod}+{base}"[:8]
    if b0 == 10:
        return f"Fn:{b1}"
    if b0 == 13:
        return f"LED:{b1}"
    if b0 == 3:
        return f"Med:{b2}"
    return f"{b0}:{b2}"

DARK_STYLESHEET = """
QMainWindow, QWidget {
    background-color: #14161b;
    color: #e4e7ee;
    font-size: 13px;
}
QGroupBox {
    border: 1px solid #2a2f3a;
    border-radius: 8px;
    margin-top: 10px;
    padding: 12px;
    font-weight: 600;
    color: #c8d0e0;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 4px;
}
QPushButton {
    background-color: #232833;
    border: 1px solid #353c4a;
    border-radius: 6px;
    padding: 6px 14px;
    color: #e4e7ee;
}
QPushButton:hover {
    background-color: #2d3442;
    border-color: #4f8cff;
}
QPushButton:pressed {
    background-color: #1c2029;
}
QPushButton#primaryBtn {
    background-color: #3b78e7;
    border-color: #4f8cff;
    color: #ffffff;
    font-weight: 600;
}
QPushButton#primaryBtn:hover {
    background-color: #4c88f5;
}
QPushButton#dangerBtn {
    background-color: #4b2329;
    border-color: #8a3a45;
    color: #ffb8c0;
}
QPushButton#dangerBtn:hover {
    background-color: #662d35;
}
QComboBox, QSpinBox, QLineEdit, QPlainTextEdit {
    background-color: #1b1f27;
    border: 1px solid #2f3542;
    border-radius: 6px;
    padding: 5px 8px;
    color: #e4e7ee;
}
QTabWidget::pane {
    border: 1px solid #2a2f3a;
    border-radius: 8px;
    padding: 8px;
    background-color: #171a21;
}
QTabBar::tab {
    background-color: #1e222b;
    border: 1px solid #2a2f3a;
    border-bottom: none;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    padding: 8px 18px;
    margin-right: 4px;
    color: #a9b1c2;
}
QTabBar::tab:selected {
    background-color: #171a21;
    color: #ffffff;
    font-weight: 600;
}
QSlider::groove:horizontal {
    height: 6px;
    background: #2a2f3a;
    border-radius: 3px;
}
QSlider::handle:horizontal {
    background: #4f8cff;
    width: 16px;
    height: 16px;
    margin: -5px 0;
    border-radius: 8px;
}
QSlider::sub-page:horizontal {
    background: #3b78e7;
    border-radius: 3px;
}
"""


class KeyboardCanvas(QWidget):
    """Interactive visual layout of the Akko 3068S ABNT2 (70 keys)."""

    keySelected = pyqtSignal(dict)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.keys = LAYOUT_KEYS
        self.selected_slot: Optional[int] = None
        self.remapped_labels: dict[int, str] = {}
        self.accent_color = QColor("#4f8cff")
        self.setMinimumSize(780, 265)
        self.setMouseTracking(True)
        self._hovered_slot: Optional[int] = None

        # Normalize UO coordinates (y is negative in Akko's layout table)
        xs = [k["x"] for k in self.keys]
        ys = [-k["y"] for k in self.keys]
        max_x = max(k["x"] + k["w"] for k in self.keys)
        max_y = max(-k["y"] + k["h"] for k in self.keys)
        self._min_x = min(xs)
        self._min_y = min(ys)
        self._content_w = max_x - self._min_x
        self._content_h = max_y - self._min_y

    def _transform(self) -> tuple[float, float, float]:
        pad = 20.0
        sx = (self.width() - 2 * pad) / max(1.0, self._content_w)
        sy = (self.height() - 2 * pad) / max(1.0, self._content_h)
        scale = min(sx, sy)
        ox = (self.width() - self._content_w * scale) / 2.0 - self._min_x * scale
        oy = (self.height() - self._content_h * scale) / 2.0 - self._min_y * scale
        return scale, ox, oy

    def _key_rect(self, k: dict, scale: float, ox: float, oy: float) -> QRectF:
        x = k["x"] * scale + ox
        y = (-k["y"]) * scale + oy
        w = k["w"] * scale
        h = k["h"] * scale
        return QRectF(x, y, w, h)

    def _hit_test(self, pos) -> Optional[dict]:
        scale, ox, oy = self._transform()
        for k in self.keys:
            if self._key_rect(k, scale, ox, oy).contains(pos.x(), pos.y()):
                return k
        return None

    def mouseMoveEvent(self, event) -> None:
        hit = self._hit_test(event.position())
        slot = hit["slot"] if hit else None
        if slot != self._hovered_slot:
            self._hovered_slot = slot
            self.setCursor(Qt.CursorShape.PointingHandCursor if hit else Qt.CursorShape.ArrowCursor)
            self.update()

    def mousePressEvent(self, event) -> None:
        hit = self._hit_test(event.position())
        if hit:
            self.selected_slot = hit["slot"]
            self.keySelected.emit(hit)
            self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        # Keyboard chassis background
        chassis = self.rect().adjusted(6, 6, -6, -6)
        painter.setBrush(QBrush(QColor("#1c2028")))
        painter.setPen(QPen(QColor("#303645"), 1.5))
        painter.drawRoundedRect(chassis, 12, 12)

        scale, ox, oy = self._transform()
        font = QFont("Sans Serif", max(7, int(9 * scale)))
        painter.setFont(font)

        for k in self.keys:
            r = self._key_rect(k, scale, ox, oy)
            slot = k["slot"]
            is_sel = slot == self.selected_slot
            is_hov = slot == self._hovered_slot
            is_remapped = slot in self.remapped_labels

            if is_sel:
                bg = QColor("#2a4a7f")
                border = self.accent_color
                bw = 2.0
            elif is_remapped:
                bg = QColor("#273b32")
                border = QColor("#45c486")
                bw = 1.5
            elif is_hov:
                bg = QColor("#2d3442")
                border = QColor("#5d6880")
                bw = 1.3
            else:
                bg = QColor("#232732")
                border = QColor("#383f4f")
                bw = 1.0

            painter.setBrush(QBrush(bg))
            painter.setPen(QPen(border, bw))
            painter.drawRoundedRect(r, 5, 5)

            label = self.remapped_labels.get(slot, k["name"])
            painter.setPen(QColor("#eef2fa") if (is_sel or is_remapped) else QColor("#cfd6e4"))
            painter.drawText(r.adjusted(2, 2, -2, -2), Qt.AlignmentFlag.AlignCenter, label)


class AkkoMainWindow(QMainWindow):
    def __init__(
        self,
        device_path: Optional[str] = None,
        force_mock: bool = False,
        allow_unknown_model: bool = False,
    ) -> None:
        super().__init__()
        self.setWindowTitle(f"{DISPLAY_NAME} — Linux Driver")
        self.resize(960, 680)
        self.setStyleSheet(DARK_STYLESHEET)

        self.kb: Optional[AkkoKeyboard] = None
        self._allow_unknown_model = allow_unknown_model
        self._current_rgb = 0xFF5500
        self._selected_key: Optional[dict] = None
        self._updating_ui = False
        self._layer_labels: dict[int, dict[int, str]] = {0: {}, 1: {}, 2: {}}

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        # Header
        header = QHBoxLayout()
        title_box = QVBoxLayout()
        self.title_label = QLabel(DISPLAY_NAME)
        self.title_label.setStyleSheet("font-size: 20px; font-weight: 700; color: #ffffff;")
        self.status_label = QLabel("Disconnected")
        self.status_label.setStyleSheet("font-size: 12px; color: #9aa4b8;")
        title_box.addWidget(self.title_label)
        title_box.addWidget(self.status_label)
        header.addLayout(title_box)
        header.addStretch()

        header.addWidget(QLabel("Profile:"))
        self.profile_combo = QComboBox()
        self.profile_combo.addItems(["Profile 1", "Profile 2", "Profile 3", "Profile 4"])
        self.profile_combo.currentIndexChanged.connect(self._on_profile_changed)
        header.addWidget(self.profile_combo)

        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.clicked.connect(self._refresh_from_device)
        header.addWidget(self.refresh_btn)

        self.reset_btn = QPushButton("Factory Reset")
        self.reset_btn.setObjectName("dangerBtn")
        self.reset_btn.clicked.connect(self._on_factory_reset)
        header.addWidget(self.reset_btn)
        root.addLayout(header)

        # Banner for demo / permission notice
        self.banner = QLabel("")
        self.banner.setWordWrap(True)
        self.banner.setStyleSheet(
            "background-color: #2f2618; border: 1px solid #8a6429; border-radius: 6px; "
            "padding: 8px 12px; color: #ffd694; font-size: 12px;"
        )
        self.banner.hide()
        root.addWidget(self.banner)

        # Tabs
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_lighting_tab(), "Lighting")
        self.tabs.addTab(self._build_keymap_tab(), "Keymap (ABNT2)")
        self.tabs.addTab(self._build_settings_tab(), "Settings")
        self.tabs.addTab(self._build_diag_tab(), "Diagnostics")
        root.addWidget(self.tabs, 1)

        self._connect(device_path, force_mock)

    def _log(self, msg: str) -> None:
        if hasattr(self, "log_view"):
            self.log_view.appendPlainText(msg)

    def _connect(self, device_path: Optional[str], force_mock: bool) -> None:
        if force_mock:
            self.kb = AkkoKeyboard(mock=True, logger=self._log)
            self.kb.open()
            self.status_label.setText("DEMO mode (3151:4010)")
            self.banner.setText("Running in DEMO mode (--mock). Changes are simulated and not sent to hardware.")
            self.banner.show()
            self._refresh_from_device()
            return

        devs = find_devices()
        if not devs and not device_path:
            self.kb = AkkoKeyboard(mock=True, logger=self._log)
            self.kb.open()
            self.status_label.setText("Not detected — DEMO mode")
            self.banner.setText("Akko 3068S ABNT2 (3151:4010) was not detected. Running in DEMO mode.")
            self.banner.show()
            self._refresh_from_device()
            return

        target_path = device_path or devs[0].path
        try:
            self.kb = AkkoKeyboard(
                dev_path=target_path,
                mock=False,
                logger=self._log,
                allow_unknown_model=self._allow_unknown_model,
            )
            self.kb.open()
            self.status_label.setText(f"Connected: {target_path} (3151:4010)")
            self.banner.hide()
            self._refresh_from_device()
        except PermissionError as exc:
            self.kb = AkkoKeyboard(mock=True, logger=self._log)
            self.kb.open()
            self.status_label.setText(f"No permission on {target_path} — DEMO mode")
            self.banner.setText(f"{exc}\n\n{format_udev_error_help()}")
            self.banner.show()
            self._refresh_from_device()
        except Exception as exc:
            self.kb = AkkoKeyboard(mock=True, logger=self._log)
            self.kb.open()
            self.status_label.setText("Error — DEMO mode")
            self.banner.setText(f"Failed to open keyboard: {exc}")
            self.banner.show()

    # --- Lighting Tab ---
    def _build_lighting_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        grp = QGroupBox("Backlight Effect")
        form = QFormLayout(grp)

        self.mode_combo = QComboBox()
        for mode_id, _, label, *_ in LIGHT_MODES:
            self.mode_combo.addItem(label, mode_id)
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        form.addRow("Effect:", self.mode_combo)

        self.option_combo = QComboBox()
        self.option_combo.currentIndexChanged.connect(self._maybe_live_apply_light)
        form.addRow("Direction / Slot:", self.option_combo)

        bright_row = QHBoxLayout()
        self.bright_slider = QSlider(Qt.Orientation.Horizontal)
        self.bright_slider.setRange(0, MAX_BRIGHTNESS)
        self.bright_slider.setValue(4)
        self.bright_slider.valueChanged.connect(self._on_bright_changed)
        self.bright_label = QLabel("4 / 4")
        self.bright_label.setMinimumWidth(42)
        bright_row.addWidget(self.bright_slider)
        bright_row.addWidget(self.bright_label)
        form.addRow("Brightness:", bright_row)

        speed_row = QHBoxLayout()
        self.speed_slider = QSlider(Qt.Orientation.Horizontal)
        self.speed_slider.setRange(0, MAX_SPEED)
        self.speed_slider.setValue(3)
        self.speed_slider.valueChanged.connect(self._on_speed_changed)
        self.speed_label = QLabel("3 / 5")
        self.speed_label.setMinimumWidth(42)
        speed_row.addWidget(self.speed_slider)
        speed_row.addWidget(self.speed_label)
        form.addRow("Speed:", speed_row)

        self.dazzle_check = QCheckBox("Rainbow (Dazzle) mode")
        self.dazzle_check.stateChanged.connect(self._maybe_live_apply_light)
        form.addRow("Color Mode:", self.dazzle_check)

        color_row = QHBoxLayout()
        self.color_preview = QPushButton("#FF5500")
        self.color_preview.setMinimumWidth(110)
        self.color_preview.clicked.connect(self._pick_color)
        color_row.addWidget(self.color_preview)
        for cname, cval in COMMON_COLORS:
            sw = QPushButton("")
            sw.setFixedSize(26, 26)
            sw.setToolTip(cname)
            sw.setStyleSheet(
                f"background-color: #{cval:06X}; border: 1px solid #444; border-radius: 13px; padding: 0;"
            )
            sw.clicked.connect(lambda _, v=cval: self._set_color(v))
            color_row.addWidget(sw)
        color_row.addStretch()
        form.addRow("Color:", color_row)

        layout.addWidget(grp)

        btns = QHBoxLayout()
        self.live_apply_check = QCheckBox("Apply live on change")
        self.live_apply_check.setChecked(True)
        btns.addWidget(self.live_apply_check)
        btns.addStretch()
        apply_btn = QPushButton("Apply Lighting")
        apply_btn.setObjectName("primaryBtn")
        apply_btn.clicked.connect(self._apply_lighting)
        btns.addWidget(apply_btn)
        layout.addLayout(btns)
        layout.addStretch()

        self._update_color_button()
        self._on_mode_changed()
        return tab

    def _update_color_button(self) -> None:
        hx = f"#{self._current_rgb:06X}"
        r = (self._current_rgb >> 16) & 0xFF
        g = (self._current_rgb >> 8) & 0xFF
        b = self._current_rgb & 0xFF
        lum = 0.299 * r + 0.587 * g + 0.114 * b
        fg = "#111111" if lum > 150 else "#ffffff"
        self.color_preview.setText(hx)
        self.color_preview.setStyleSheet(
            f"background-color: {hx}; color: {fg}; border: 1px solid #555; border-radius: 6px; font-weight: 600;"
        )

    def _pick_color(self) -> None:
        initial = QColor(f"#{self._current_rgb:06X}")
        col = QColorDialog.getColor(initial, self, "Choose Backlight Color")
        if col.isValid():
            self._set_color((col.red() << 16) | (col.green() << 8) | col.blue())

    def _set_color(self, rgb: int) -> None:
        self._current_rgb = rgb & 0xFFFFFF
        self._update_color_button()
        self.dazzle_check.setChecked(False)
        self._maybe_live_apply_light()

    def _on_mode_changed(self) -> None:
        mode_id = self.mode_combo.currentData()
        info = LIGHT_MODE_BY_ID.get(mode_id)
        if not info:
            return
        _, _, _, has_speed, has_color, options = info
        self.speed_slider.setEnabled(has_speed)
        self.color_preview.setEnabled(has_color)
        self.dazzle_check.setEnabled(has_color)
        self.option_combo.blockSignals(True)
        self.option_combo.clear()
        if options:
            for label, val in options:
                self.option_combo.addItem(label, val)
            self.option_combo.setEnabled(True)
        else:
            self.option_combo.addItem("Default", 0)
            self.option_combo.setEnabled(False)
        self.option_combo.blockSignals(False)
        self._maybe_live_apply_light()

    def _on_bright_changed(self, v: int) -> None:
        self.bright_label.setText(f"{v} / {MAX_BRIGHTNESS}")
        self._maybe_live_apply_light()

    def _on_speed_changed(self, v: int) -> None:
        self.speed_label.setText(f"{v} / {MAX_SPEED}")
        self._maybe_live_apply_light()

    def _maybe_live_apply_light(self) -> None:
        if self._updating_ui or not self.live_apply_check.isChecked():
            return
        if self.kb and self.kb.is_connected:
            self._apply_lighting()

    def _apply_lighting(self) -> None:
        if not self.kb:
            return
        try:
            self.kb.set_light_setting(
                LightSettings(
                    mode_id=int(self.mode_combo.currentData()),
                    brightness=int(self.bright_slider.value()),
                    speed=int(self.speed_slider.value()),
                    option=int(self.option_combo.currentData() or 0),
                    dazzle=self.dazzle_check.isChecked(),
                    rgb=self._current_rgb,
                )
            )
        except Exception as exc:
            QMessageBox.warning(self, "Lighting Error", str(exc))

    # --- Keymap Tab ---
    def _build_keymap_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        top = QHBoxLayout()
        top.addWidget(QLabel("Layer:"))
        self.layer_combo = QComboBox()
        self.layer_combo.addItems(["Main Layer", "Fn Layer 1 (Win)", "Fn Layer 2 (Mac/Alt)"])
        self.layer_combo.currentIndexChanged.connect(self._on_layer_changed)
        top.addWidget(self.layer_combo)
        top.addStretch()
        top.addWidget(QLabel("Click any key below to remap it"))
        layout.addLayout(top)

        self.canvas = KeyboardCanvas()
        self.canvas.keySelected.connect(self._on_key_selected)
        layout.addWidget(self.canvas, 1)

        remap_grp = QGroupBox("Remap Selected Key")
        remap_row = QHBoxLayout(remap_grp)
        self.sel_key_label = QLabel("No key selected")
        self.sel_key_label.setMinimumWidth(180)
        remap_row.addWidget(self.sel_key_label)

        remap_row.addWidget(QLabel("Map to:"))
        self.remap_combo = QComboBox()
        for label, tup in HID_KEYCODES:
            self.remap_combo.addItem(label, tup)
        remap_row.addWidget(self.remap_combo, 1)

        apply_key_btn = QPushButton("Assign Key")
        apply_key_btn.setObjectName("primaryBtn")
        apply_key_btn.clicked.connect(self._apply_key_remap)
        remap_row.addWidget(apply_key_btn)
        layout.addWidget(remap_grp)
        return tab

    def _on_layer_changed(self, idx: int) -> None:
        self.canvas.remapped_labels = dict(self._layer_labels.get(idx, {}))
        self.canvas.update()

    def _on_key_selected(self, key_info: dict) -> None:
        self._selected_key = key_info
        name = key_info["name"].replace("\n", " ")
        self.sel_key_label.setText(f"Key: <b>{name}</b> (slot {key_info['slot']})")

    def _apply_key_remap(self) -> None:
        if not self.kb or not self._selected_key:
            QMessageBox.information(self, "Remap Key", "Select a key on the keyboard diagram first.")
            return
        slot = self._selected_key["slot"]
        tup = self.remap_combo.currentData()
        label = self.remap_combo.currentText()
        layer_idx = self.layer_combo.currentIndex()
        try:
            if layer_idx == 0:
                self.kb.set_key_simple(slot, tup)
            else:
                self.kb.set_fn_key_simple(slot, tup, layer=layer_idx - 1)
            short_label = label.replace("Media: ", "")[:8]
            self._layer_labels.setdefault(layer_idx, {})[slot] = short_label
            self.canvas.remapped_labels[slot] = short_label
            self.canvas.update()
        except Exception as exc:
            QMessageBox.warning(self, "Remap Error", str(exc))

    # --- Settings Tab ---
    def _build_settings_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        perf = QGroupBox("Performance & Options")
        pf = QFormLayout(perf)

        self.polling_combo = QComboBox()
        for hz, _ in POLLING_RATES:
            self.polling_combo.addItem(f"{hz} Hz", hz)
        pf.addRow("Polling Rate:", self.polling_combo)

        self.debounce_spin = QSpinBox()
        self.debounce_spin.setRange(1, 50)
        self.debounce_spin.setSuffix(" ms")
        self.debounce_spin.setToolTip(
            "Wait time after a switch closes/opens to ignore electrical bounce (double-typing). "
            "Minimum is 1 ms (0 ms causes a firmware timer bug on 3068S FW 0x0502)."
        )
        deb_row = QHBoxLayout()
        deb_row.addWidget(self.debounce_spin)
        deb_hint = QLabel("Lower = faster response; raise if a key double-types.")
        deb_hint.setStyleSheet("color: #7f899e; font-size: 11px;")
        deb_row.addWidget(deb_hint)
        deb_row.addStretch()
        pf.addRow("Debounce Time:", deb_row)

        self.os_combo = QComboBox()
        self.os_combo.addItems(["Windows", "macOS"])
        pf.addRow("OS Mode:", self.os_combo)

        self.win_lock_chk = QCheckBox("Lock Win / Super Key")
        self.swap_wasd_chk = QCheckBox("Swap WASD ↔ Arrow Keys")
        self.led_off_chk = QCheckBox("Disable Backlight LEDs")
        pf.addRow("", self.win_lock_chk)
        pf.addRow("", self.swap_wasd_chk)
        pf.addRow("", self.led_off_chk)
        layout.addWidget(perf)

        wired_note = QLabel(
            "Note: Wireless sleep timers and Power Save Mode are hidden because "
            "Akko 3068S ABNT2 (yc500_3068s_abnt2_dm) is wired-only."
        )
        wired_note.setWordWrap(True)
        wired_note.setStyleSheet("color: #7f899e; font-size: 11px; padding: 4px 2px;")
        layout.addWidget(wired_note)

        btns = QHBoxLayout()
        btns.addStretch()
        save_btn = QPushButton("Apply Settings")
        save_btn.setObjectName("primaryBtn")
        save_btn.clicked.connect(self._apply_settings)
        btns.addWidget(save_btn)
        layout.addLayout(btns)
        layout.addStretch()
        return tab

    def _apply_settings(self) -> None:
        if not self.kb:
            return
        try:
            self.kb.set_report_rate(int(self.polling_combo.currentData()))
            self.kb.set_debounce(int(self.debounce_spin.value()))
            self.kb.set_keyboard_option(
                KeyboardOptions(
                    win_key_lock=self.win_lock_chk.isChecked(),
                    is_mac=self.os_combo.currentIndex() == 1,
                    swap_wasd_arrows=self.swap_wasd_chk.isChecked(),
                    led_off=self.led_off_chk.isChecked(),
                )
            )
            self._log("Settings applied.")
        except Exception as exc:
            QMessageBox.warning(self, "Settings Error", str(exc))

    # --- Diagnostics Tab ---
    def _build_diag_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        send_row = QHBoxLayout()
        self.raw_input = QLineEdit("80")
        self.raw_input.setPlaceholderText("Hex bytes, e.g. 80 or 87")
        send_row.addWidget(QLabel("Raw CMD:"))
        send_row.addWidget(self.raw_input, 1)
        self.cs_combo = QComboBox()
        self.cs_combo.addItem("BIT7", CHECKSUM_BIT7)
        self.cs_combo.addItem("BIT8", CHECKSUM_BIT8)
        self.cs_combo.addItem("NONE", CHECKSUM_NONE)
        send_row.addWidget(self.cs_combo)
        send_btn = QPushButton("Send & Read")
        send_btn.clicked.connect(self._send_raw)
        send_row.addWidget(send_btn)
        layout.addLayout(send_row)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setFont(QFont("Monospace", 10))
        layout.addWidget(self.log_view, 1)

        clear_btn = QPushButton("Clear Log")
        clear_btn.clicked.connect(self.log_view.clear)
        layout.addWidget(clear_btn, alignment=Qt.AlignmentFlag.AlignRight)
        return tab

    def _send_raw(self) -> None:
        if not self.kb:
            return
        try:
            payload = bytes.fromhex(self.raw_input.text().replace(" ", ""))
            cs = int(self.cs_combo.currentData())
            self.kb.query(payload, checksum_type=cs)
        except Exception as exc:
            QMessageBox.warning(self, "Raw Command Error", str(exc))

    # --- State Sync ---
    def _refresh_from_device(self) -> None:
        if not self.kb:
            return
        self._updating_ui = True
        try:
            st = self.kb.read_all()
            if st.firmware is not None:
                mode_tag = "DEMO" if self.kb.mock else self.kb.dev_path
                self.status_label.setText(f"{mode_tag}  |  3151:4010  |  FW 0x{st.firmware:04X}")

            self.profile_combo.setCurrentIndex(max(0, min(3, st.profile)))

            idx = self.mode_combo.findData(st.light.mode_id)
            if idx >= 0:
                self.mode_combo.setCurrentIndex(idx)
            self.bright_slider.setValue(st.light.brightness)
            self.speed_slider.setValue(st.light.speed)
            self.dazzle_check.setChecked(st.light.dazzle)
            self._current_rgb = st.light.rgb
            self._update_color_button()
            oidx = self.option_combo.findData(st.light.option)
            if oidx >= 0:
                self.option_combo.setCurrentIndex(oidx)

            pidx = self.polling_combo.findData(st.polling_hz)
            if pidx >= 0:
                self.polling_combo.setCurrentIndex(pidx)
            self.debounce_spin.setValue(st.debounce_ms)
            self.os_combo.setCurrentIndex(1 if st.options.is_mac else 0)
            self.win_lock_chk.setChecked(st.options.win_key_lock)
            self.swap_wasd_chk.setChecked(st.options.swap_wasd_arrows)
            self.led_off_chk.setChecked(st.options.led_off)

            # Read real onboard key matrices for Main, Fn Layer 1, and Fn Layer 2
            self._load_onboard_layers()
        except OSError as exc:
            if exc.errno == 19:  # ENODEV: keyboard re-enumerated on a new /dev/hidrawX
                self._log("Device re-enumerated (ENODEV); reconnecting...")
                self.kb.close()
                self._connect(None, False)
                return
            self._log(f"Refresh error: {exc}")
        except Exception as exc:
            self._log(f"Refresh error: {exc}")
        finally:
            self._updating_ui = False

    def _load_onboard_layers(self) -> None:
        if not self.kb:
            return
        matrices = [
            (0, self.kb.get_key_matrix(), DEFAULT_MATRIX),
            (1, self.kb.get_fn_matrix(0), DEFAULT_FN_MATRIX),
            (2, self.kb.get_fn_matrix(1), DEFAULT_FN_MATRIX),
        ]
        self._layer_labels = {0: {}, 1: {}, 2: {}}
        for layer_idx, raw, default_mat in matrices:
            labels: dict[int, str] = {}
            for k in LAYOUT_KEYS:
                slot = k["slot"]
                entry = tuple(raw[4 * slot : 4 * slot + 4])
                if layer_idx == 0:
                    dfn = tuple(default_mat[4 * slot : 4 * slot + 4])
                    if entry != dfn:
                        labels[slot] = decode_matrix_entry(entry)
                else:
                    if entry != (0, 0, 0, 0):
                        labels[slot] = decode_matrix_entry(entry)
            self._layer_labels[layer_idx] = labels

        cur = self.layer_combo.currentIndex()
        self.canvas.remapped_labels = dict(self._layer_labels.get(cur, {}))
        self.canvas.update()

    def _on_profile_changed(self, idx: int) -> None:
        if self._updating_ui or not self.kb:
            return
        try:
            self.kb.set_profile(idx)
            self._refresh_from_device()
        except Exception as exc:
            QMessageBox.warning(self, "Profile Error", str(exc))

    def _on_factory_reset(self) -> None:
        if not self.kb:
            return
        reply = QMessageBox.question(
            self,
            "Factory Reset",
            "Reset the Akko 3068S ABNT2 to factory defaults? All onboard remaps and lighting settings will be reset.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            try:
                self.kb.reset_keyboard()
                self._layer_labels = {0: {}, 1: {}, 2: {}}
                self.canvas.remapped_labels.clear()
                self.canvas.update()
                self._refresh_from_device()
            except Exception as exc:
                QMessageBox.warning(self, "Reset Error", str(exc))

    def closeEvent(self, event) -> None:
        if self.kb:
            self.kb.close()
        super().closeEvent(event)


def main() -> int:
    parser = argparse.ArgumentParser(description="Akko 3068S ABNT2 Linux GUI")
    parser.add_argument("--device", help="Explicit /dev/hidrawX path")
    parser.add_argument("--mock", action="store_true", help="Launch in demo mode")
    parser.add_argument("--force", action="store_true", help="Skip Akko 3068S ABNT2 model ID safety check")
    args = parser.parse_args()

    app = QApplication(sys.argv)
    app.setApplicationName("Akko 3068S ABNT2")
    win = AkkoMainWindow(
        device_path=args.device,
        force_mock=args.mock,
        allow_unknown_model=args.force,
    )
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
