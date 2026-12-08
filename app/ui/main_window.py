from __future__ import annotations

import os
import sys
import time
import zipfile
from typing import Optional

import cv2
import numpy as np
from PyQt5.QtCore import Qt, QTimer, QUrl, QSize
from PyQt5.QtGui import QIcon, QImage, QPixmap
from PyQt5.QtMultimedia import QMediaPlayer, QMediaContent
from PyQt5.QtWidgets import (
    QDockWidget,
    QDialog,
    QAction,
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QSplitter,
    QSystemTrayIcon,
    QTabWidget,
    QVBoxLayout,
    QWidget,
    QInputDialog,
    QMenu,
    QStyle,
)

from ..models import Profile, AppConfig, MatchResult
from ..storage import (
    APP_DIR,
    CONFIG_PATH,
    PROFILES_DIR,
    ensure_dirs,
    ensure_profile_dirs,
    load_config,
    save_config,
    resolve_path,
    profile_images_dir,
    import_old_config,
)
from ..core.engine import MonitorWorker
from ..core.capture import capture_region
from ..core.detector import load_templates, find_matches, draw_matches
from .overlay import RegionSelector


def bgr_to_pixmap(frame_bgr: np.ndarray, max_size: QSize | None = None) -> QPixmap:
    rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
    h, w, ch = rgb.shape
    qimg = QImage(rgb.data, w, h, ch * w, QImage.Format_RGB888).copy()
    pix = QPixmap.fromImage(qimg)
    if max_size:
        pix = pix.scaled(max_size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    return pix


class TelegramSettingsDialog(QDialog):
    def __init__(self, profile: Profile, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Настройки Telegram")
        self.setMinimumWidth(520)
        layout = QFormLayout(self)

        self.enabled = QCheckBox("Включить Telegram для этого профиля")
        self.enabled.setChecked(profile.telegram_enabled)
        layout.addRow(self.enabled)

        self.mode = QComboBox()
        self.mode.addItems(["bot_api", "exe"])
        i = self.mode.findText(profile.telegram_mode)
        if i >= 0: self.mode.setCurrentIndex(i)
        layout.addRow("Режим:", self.mode)

        self.token = QLineEdit(profile.telegram_bot_token)
        self.token.setPlaceholderText("123456:ABCDEF...")
        layout.addRow("Bot token:", self.token)

        self.chat_id = QLineEdit(profile.telegram_chat_id)
        self.chat_id.setPlaceholderText("Например 123456789 или -100...")
        layout.addRow("Chat ID:", self.chat_id)

        exe_row = QHBoxLayout()
        self.exe = QLineEdit(profile.telegram_exe)
        browse = QPushButton("...")
        browse.clicked.connect(self._browse)
        exe_row.addWidget(self.exe, 1)
        exe_row.addWidget(browse)
        layout.addRow("Telegram exe (legacy):", exe_row)

        self.cooldown = QDoubleSpinBox()
        self.cooldown.setRange(0, 3600); self.cooldown.setSingleStep(0.5)
        self.cooldown.setValue(float(profile.telegram_cooldown))
        layout.addRow("Кулдаун (сек):", self.cooldown)

        self.message = QLineEdit(profile.telegram_message)
        layout.addRow("Текст сообщения:", self.message)

        self.screenshot = QCheckBox("Прикладывать скриншот (Bot API)")
        self.screenshot.setChecked(profile.send_screenshot)
        layout.addRow(self.screenshot)

        hint = QLabel("Для Bot API: создайте бота у @BotFather, вставьте token и chat_id.\n"
                      "Переменные в тексте: {profile}, {count}.")
        hint.setWordWrap(True)
        hint.setStyleSheet("color:#888;")
        layout.addRow(hint)

        btns = QHBoxLayout()
        self.test_btn = QPushButton("Тест")
        self.test_btn.clicked.connect(self._test)
        ok = QPushButton("Сохранить")
        cancel = QPushButton("Отмена")
        ok.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        btns.addWidget(self.test_btn)
        btns.addStretch(1)
        btns.addWidget(ok)
        btns.addWidget(cancel)
        layout.addRow(btns)

    def _browse(self):
        f, _ = QFileDialog.getOpenFileName(self, "Telegram exe", self.exe.text() or APP_DIR, "Exe (*.exe);;All (*.*)")
        if f:
            self.exe.setText(f)

    def apply(self, profile: Profile):
        profile.telegram_enabled = self.enabled.isChecked()
        profile.telegram_mode = self.mode.currentText()
        profile.telegram_bot_token = self.token.text().strip()
        profile.telegram_chat_id = self.chat_id.text().strip()
        profile.telegram_exe = self.exe.text().strip()
        profile.telegram_cooldown = self.cooldown.value()
        profile.telegram_message = self.message.text().strip() or "Найдено совпадение: {profile} ({count})"
        profile.send_screenshot = self.screenshot.isChecked()

    def _test(self):
        from ..core.actions import send_telegram_bot_api, send_telegram_exe
        mode = self.mode.currentText()
        msg = (self.message.text().strip() or "Тест ImageSearchBot")
        try:
            msg = msg.format(profile="Тест", count=1)
        except Exception:
            pass
        if mode == "bot_api":
            ok, detail = send_telegram_bot_api(self.token.text().strip(), self.chat_id.text().strip(), msg, None)
        else:
            ok, detail = send_telegram_exe(self.exe.text().strip(), msg)
        if ok:
            QMessageBox.information(self, "Telegram", "Сообщение отправлено.")
        else:
            QMessageBox.warning(self, "Telegram", f"Ошибка: {detail}")


class ProfileEditor(QWidget):
    def __init__(self, main: "MainWindow"):
        super().__init__()
        self.main = main
        self.profile: Optional[Profile] = None
        self._loading = False
        self._build()

    def _build(self):
        root = QVBoxLayout(self)

        # header
        head = QHBoxLayout()
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("Имя профиля")
        self.name_edit.textChanged.connect(self._on_changed)
        self.enabled_cb = QCheckBox("Включён")
        self.enabled_cb.stateChanged.connect(self._on_changed)
        head.addWidget(QLabel("Имя:"))
        head.addWidget(self.name_edit, 1)
        head.addWidget(self.enabled_cb)
        root.addLayout(head)

        tabs = QTabWidget()
        tabs.setUsesScrollButtons(True)
        tabs.setElideMode(Qt.ElideNone)
        tabs.setDocumentMode(False)
        root.addWidget(tabs, 1)

        # --- Area/Matching tab
        area_tab = QWidget()
        area_layout = QVBoxLayout(area_tab)
        form_wrap = QWidget()
        area_form = QFormLayout(form_wrap)
        area_form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        area_form.setFormAlignment(Qt.AlignLeft | Qt.AlignTop)
        area_form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        area_form.setHorizontalSpacing(12)
        area_form.setVerticalSpacing(10)
        area_layout.addWidget(form_wrap)

        area_row = QHBoxLayout()
        self.x1 = QSpinBox(); self.x1.setRange(-10000, 10000)
        self.y1 = QSpinBox(); self.y1.setRange(-10000, 10000)
        self.x2 = QSpinBox(); self.x2.setRange(-10000, 10000)
        self.y2 = QSpinBox(); self.y2.setRange(-10000, 10000)
        for w, lbl in [(self.x1, "X1"), (self.y1, "Y1"), (self.x2, "X2"), (self.y2, "Y2")]:
            area_row.addWidget(QLabel(lbl))
            area_row.addWidget(w)
            w.valueChanged.connect(self._on_changed)
        self.pick_area_btn = QPushButton("Выделить на экране")
        self.pick_area_btn.clicked.connect(self.main.pick_region)
        area_row.addWidget(self.pick_area_btn)
        area_wrap = QWidget()
        area_wrap.setLayout(area_row)
        area_form.addRow("Область:", area_wrap)

        self.method = QComboBox()
        self.method.addItems(["TM_CCOEFF_NORMED", "TM_SQDIFF_NORMED", "TM_CCORR_NORMED"])
        self.method.currentTextChanged.connect(self._on_changed)
        area_form.addRow("Метод:", self.method)

        self.threshold = QDoubleSpinBox()
        self.threshold.setRange(0.01, 1.0); self.threshold.setSingleStep(0.01); self.threshold.setDecimals(2)
        self.threshold.valueChanged.connect(self._on_changed)
        area_form.addRow("Порог совпадения:", self.threshold)

        self.interval = QDoubleSpinBox()
        self.interval.setRange(0.1, 60.0); self.interval.setSingleStep(0.1); self.interval.setDecimals(2)
        self.interval.valueChanged.connect(self._on_changed)
        area_form.addRow("Интервал проверки (сек):", self.interval)

        self.max_matches = QSpinBox()
        self.max_matches.setRange(-1, 999); self.max_matches.setSpecialValueText("без лимита")
        self.max_matches.valueChanged.connect(self._on_changed)
        area_form.addRow("Макс. совпадений:", self.max_matches)

        self.images_folder = QLineEdit()
        self.images_folder.setMinimumHeight(32)
        browse_img = QPushButton("Выбрать...")
        open_img = QPushButton("Открыть")
        browse_img.setMinimumHeight(32)
        open_img.setMinimumHeight(32)
        browse_img.clicked.connect(self._browse_images)
        open_img.clicked.connect(self._open_images)
        img_row = QHBoxLayout()
        img_row.setContentsMargins(0, 0, 0, 0)
        img_row.setSpacing(8)
        img_row.addWidget(self.images_folder, 1)
        img_row.addWidget(browse_img)
        img_row.addWidget(open_img)
        img_wrap = QWidget()
        img_wrap.setLayout(img_row)
        self.images_folder.textChanged.connect(self._on_changed)
        area_form.addRow("Папка шаблонов:", img_wrap)

        # log widgets (placed at bottom of Search tab)
        self.log = QPlainTextEdit(); self.log.setReadOnly(True); self.log.setMaximumBlockCount(2000)
        self.log.setPlaceholderText("Лог выбранного профиля...")
        clear_log = QPushButton("Очистить лог")

        log_box = QGroupBox("Лог профиля")
        log_box_layout = QVBoxLayout(log_box)
        log_box_layout.addWidget(self.log, 1)
        log_box_layout.addWidget(clear_log)
        self.log.setMinimumHeight(160)
        area_layout.addWidget(log_box, 1)
        tabs.addTab(area_tab, "Поиск")

        # --- Actions tab
        act_tab = QWidget()
        act_form = QFormLayout(act_tab)
        act_form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        act_form.setFormAlignment(Qt.AlignLeft | Qt.AlignTop)
        act_form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        act_form.setHorizontalSpacing(12)
        act_form.setVerticalSpacing(10)

        self.sound_enabled = QCheckBox("Включить звук")
        self.sound_enabled.stateChanged.connect(self._on_changed)
        act_form.addRow(self.sound_enabled)

        self.sound_file = QLineEdit()
        snd_browse = QPushButton("...")
        snd_browse.clicked.connect(self._browse_sound)
        snd_row = QHBoxLayout(); snd_row.setContentsMargins(0,0,0,0); snd_row.setSpacing(8)
        snd_row.addWidget(self.sound_file, 1); snd_row.addWidget(snd_browse)
        snd_wrap = QWidget(); snd_wrap.setLayout(snd_row)
        self.sound_file.textChanged.connect(self._on_changed)
        act_form.addRow("Файл звука:", snd_wrap)

        self.sound_volume = QSlider(Qt.Horizontal)
        self.sound_volume.setRange(0, 100)
        self.sound_volume.valueChanged.connect(self._on_changed)
        act_form.addRow("Громкость:", self.sound_volume)

        self.sound_cooldown = QDoubleSpinBox()
        self.sound_cooldown.setRange(0, 3600); self.sound_cooldown.setSingleStep(0.5)
        self.sound_cooldown.valueChanged.connect(self._on_changed)
        act_form.addRow("Кулдаун звука (сек):", self.sound_cooldown)

        tg_row = QHBoxLayout()
        self.telegram_enabled = QCheckBox("Включить Telegram")
        self.telegram_enabled.stateChanged.connect(self._on_changed)
        self.tg_settings_btn = QPushButton("Настройки Telegram...")
        self.tg_settings_btn.clicked.connect(self._open_telegram_settings)
        tg_row.addWidget(self.telegram_enabled)
        tg_row.addWidget(self.tg_settings_btn)
        tg_row.addStretch(1)
        act_form.addRow(tg_row)

        self.tg_summary = QLabel("")
        self.tg_summary.setStyleSheet("color:#aaa;")
        act_form.addRow("Текущие:", self.tg_summary)

        # hidden holders for telegram settings (edited via dialog)
        self.telegram_mode = QComboBox(); self.telegram_mode.addItems(["bot_api", "exe"]); self.telegram_mode.setVisible(False)
        self.tg_token = QLineEdit(); self.tg_token.setVisible(False)
        self.tg_chat = QLineEdit(); self.tg_chat.setVisible(False)
        self.tg_exe = QLineEdit(); self.tg_exe.setVisible(False)
        self.tg_cooldown = QDoubleSpinBox(); self.tg_cooldown.setRange(0, 3600); self.tg_cooldown.setSingleStep(0.5); self.tg_cooldown.setVisible(False)
        self.tg_message = QLineEdit(); self.tg_message.setVisible(False)
        self.send_screenshot = QCheckBox(); self.send_screenshot.setVisible(False)
        # keep signals for internal consistency
        for w in (self.telegram_mode, self.tg_token, self.tg_chat, self.tg_exe, self.tg_message):
            w.textChanged.connect(self._on_changed) if hasattr(w, 'textChanged') else w.currentTextChanged.connect(self._on_changed)
        self.tg_cooldown.valueChanged.connect(self._on_changed)
        self.send_screenshot.stateChanged.connect(self._on_changed)

        tabs.addTab(act_tab, "Действия")

        # --- Templates preview tab
        tpl_tab = QWidget()
        tpl_layout = QVBoxLayout(tpl_tab)
        tpl_btns = QHBoxLayout()
        self.refresh_tpl_btn = QPushButton("Обновить")
        self.refresh_tpl_btn.clicked.connect(self.refresh_templates)
        self.tpl_count_label = QLabel("Шаблонов: 0")
        tpl_btns.addWidget(self.refresh_tpl_btn)
        tpl_btns.addWidget(self.tpl_count_label)
        tpl_btns.addStretch(1)
        tpl_layout.addLayout(tpl_btns)
        self.tpl_scroll = QScrollArea(); self.tpl_scroll.setWidgetResizable(True)
        self.tpl_container = QWidget()
        self.tpl_grid = QGridLayout(self.tpl_container)
        self.tpl_grid.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.tpl_scroll.setWidget(self.tpl_container)
        tpl_layout.addWidget(self.tpl_scroll, 1)
        tabs.addTab(tpl_tab, "Шаблоны")

        clear_log.clicked.connect(self.log.clear)

    def set_profile(self, profile: Optional[Profile]):
        self._loading = True
        self.profile = profile
        p = profile
        enabled = p is not None
        for w in self.findChildren((QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QCheckBox, QPushButton, QSlider)):
            w.setEnabled(enabled)
        if not p:
            self._loading = False
            self.log.clear()
            self._clear_templates()
            return
        self.name_edit.setText(p.name)
        self.enabled_cb.setChecked(p.enabled)
        self.x1.setValue(int(p.search_area[0]))
        self.y1.setValue(int(p.search_area[1]))
        self.x2.setValue(int(p.search_area[2]))
        self.y2.setValue(int(p.search_area[3]))
        i = self.method.findText(p.method)
        if i >= 0: self.method.setCurrentIndex(i)
        self.threshold.setValue(float(p.match_threshold))
        self.interval.setValue(float(p.check_interval))
        self.max_matches.setValue(int(p.max_matches))
        self.images_folder.setText(p.images_folder)
        self.sound_enabled.setChecked(p.sound_enabled)
        self.sound_file.setText(p.sound_file)
        self.sound_volume.setValue(int(p.sound_volume))
        self.sound_cooldown.setValue(float(p.sound_cooldown))
        self.telegram_enabled.setChecked(p.telegram_enabled)
        mi = self.telegram_mode.findText(p.telegram_mode)
        if mi >= 0: self.telegram_mode.setCurrentIndex(mi)
        self.tg_token.setText(p.telegram_bot_token)
        self.tg_chat.setText(p.telegram_chat_id)
        self.tg_exe.setText(p.telegram_exe)
        self.tg_cooldown.setValue(float(p.telegram_cooldown))
        self.tg_message.setText(p.telegram_message)
        self.send_screenshot.setChecked(p.send_screenshot)
        self._loading = False
        self._update_tg_summary()
        self.refresh_templates()

    def apply_to_profile(self):
        p = self.profile
        if not p:
            return
        p.name = self.name_edit.text().strip() or "Профиль"
        p.enabled = self.enabled_cb.isChecked()
        p.search_area = (self.x1.value(), self.y1.value(), self.x2.value(), self.y2.value())
        p.method = self.method.currentText()
        p.match_threshold = self.threshold.value()
        p.check_interval = self.interval.value()
        p.max_matches = self.max_matches.value()
        p.images_folder = self.images_folder.text().strip()
        p.sound_enabled = self.sound_enabled.isChecked()
        p.sound_file = self.sound_file.text().strip()
        p.sound_volume = self.sound_volume.value()
        p.sound_cooldown = self.sound_cooldown.value()
        p.telegram_enabled = self.telegram_enabled.isChecked()
        p.telegram_mode = self.telegram_mode.currentText()
        p.telegram_bot_token = self.tg_token.text().strip()
        p.telegram_chat_id = self.tg_chat.text().strip()
        p.telegram_exe = self.tg_exe.text().strip()
        p.telegram_cooldown = self.tg_cooldown.value()
        p.telegram_message = self.tg_message.text().strip() or "Найдено совпадение: {profile} ({count})"
        p.send_screenshot = self.send_screenshot.isChecked()

    def _on_changed(self):
        if self._loading or not self.profile:
            return
        self.apply_to_profile()
        self.main.on_profile_edited()

    def _browse_images(self):
        d = QFileDialog.getExistingDirectory(self, "Папка с шаблонами", self.images_folder.text() or APP_DIR)
        if d:
            # store relative if inside app
            try:
                rel = os.path.relpath(d, APP_DIR)
                if not rel.startswith(".."):
                    d = rel
            except Exception:
                pass
            self.images_folder.setText(d)
            self.refresh_templates()

    def _open_images(self):
        p = self.images_folder.text().strip()
        if not p:
            return
        p = resolve_path(p)
        os.makedirs(p, exist_ok=True)
        os.startfile(p)

    def _browse_sound(self):
        f, _ = QFileDialog.getOpenFileName(self, "Файл звука", self.sound_file.text() or APP_DIR, "Audio (*.wav *.mp3 *.ogg)")
        if f:
            try:
                rel = os.path.relpath(f, APP_DIR)
                if not rel.startswith(".."):
                    f = rel
            except Exception:
                pass
            self.sound_file.setText(f)

    def _browse_tg_exe(self):
        f, _ = QFileDialog.getOpenFileName(self, "Telegram exe", self.tg_exe.text() or APP_DIR, "Exe (*.exe);;All (*.*)")
        if f:
            self.tg_exe.setText(f)

    def _clear_templates(self):
        while self.tpl_grid.count():
            item = self.tpl_grid.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()
        self.tpl_count_label.setText("Шаблонов: 0")

    def refresh_templates(self):
        self._clear_templates()
        if not self.profile:
            return
        folder = resolve_path(self.images_folder.text().strip())
        templates = load_templates(folder)
        self.tpl_count_label.setText(f"Шаблонов: {len(templates)}")
        cols = 8
        for idx, t in enumerate(templates):
            lbl = QLabel()
            pix = bgr_to_pixmap(t.image, QSize(72, 72))
            lbl.setPixmap(pix)
            lbl.setToolTip(f"{t.name}\n{t.image.shape[1]}x{t.image.shape[0]}")
            lbl.setFixedSize(76, 76)
            lbl.setAlignment(Qt.AlignCenter)
            lbl.setStyleSheet("border:1px solid #555; background:#222;")
            self.tpl_grid.addWidget(lbl, idx // cols, idx % cols)
        if not templates:
            self.tpl_grid.addWidget(QLabel("Нет шаблонов в папке."), 0, 0)

    def append_log(self, msg: str):
        self.log.appendPlainText(msg)

    def _open_telegram_settings(self):
        if not self.profile:
            return
        self.apply_to_profile()
        dlg = TelegramSettingsDialog(self.profile, self)
        if dlg.exec_() == dlg.Accepted:
            dlg.apply(self.profile)
            # reflect into hidden fields
            self._loading = True
            self.telegram_mode.setCurrentText(self.profile.telegram_mode)
            self.tg_token.setText(self.profile.telegram_bot_token)
            self.tg_chat.setText(self.profile.telegram_chat_id)
            self.tg_exe.setText(self.profile.telegram_exe)
            self.tg_cooldown.setValue(float(self.profile.telegram_cooldown))
            self.tg_message.setText(self.profile.telegram_message)
            self.send_screenshot.setChecked(self.profile.send_screenshot)
            self.telegram_enabled.setChecked(self.profile.telegram_enabled)
            self._loading = False
            self._update_tg_summary()
            self.main.on_profile_edited()

    def _update_tg_summary(self):
        p = self.profile
        if not p:
            self.tg_summary.setText("")
            return
        if p.telegram_mode == 'bot_api':
            token = (p.telegram_bot_token[:6] + '...') if p.telegram_bot_token else 'не задан'
            self.tg_summary.setText(f"Bot API | token: {token} | chat_id: {p.telegram_chat_id or 'не задан'}")
        else:
            self.tg_summary.setText(f"Exe | {p.telegram_exe or 'не задан'}")

    def set_region(self, x1, y1, x2, y2):
        self._loading = True
        self.x1.setValue(int(x1)); self.y1.setValue(int(y1))
        self.x2.setValue(int(x2)); self.y2.setValue(int(y2))
        self._loading = False
        self._on_changed()
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("ImageSearchBot 2.0")
        self.resize(1200, 760)
        ensure_dirs()
        self.cfg: AppConfig = load_config()
        self.workers: dict[str, MonitorWorker] = {}
        self.player = QMediaPlayer()
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(600)
        self._save_timer.timeout.connect(self._save_now)
        self._selector: Optional[RegionSelector] = None

        self._build_ui()
        self._apply_tech_style()
        self._build_tray()
        self._refresh_profile_list()
        if self.cfg.profiles:
            self.profile_list.setCurrentRow(0)
        self._log_app(f"Загружено профилей: {len(self.cfg.profiles)}")
        self._log_app(f"Конфиг: {CONFIG_PATH}")
        self._play_startup_sound()

    # ---------- UI ----------
    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QHBoxLayout(central)

        splitter = QSplitter()
        root.addWidget(splitter)

        # left panel
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.addWidget(QLabel("Профили"))
        self.profile_list = QListWidget()
        self.profile_list.currentRowChanged.connect(self._on_profile_selected)
        left_layout.addWidget(self.profile_list, 1)

        btns = QGridLayout()
        self.btn_add = QPushButton("Добавить")
        self.btn_dup = QPushButton("Дублировать")
        self.btn_del = QPushButton("Удалить")
        self.btn_add.clicked.connect(self.add_profile)
        self.btn_dup.clicked.connect(self.duplicate_profile)
        self.btn_del.clicked.connect(self.delete_profile)
        btns.addWidget(self.btn_add, 0, 0)
        btns.addWidget(self.btn_dup, 0, 1)
        btns.addWidget(self.btn_del, 0, 2)
        left_layout.addLayout(btns)

        run_row = QHBoxLayout()
        self.btn_start = QPushButton("Старт")
        self.btn_stop = QPushButton("Стоп")
        self.btn_test = QPushButton("Тест")
        self.btn_start.clicked.connect(self.start_current)
        self.btn_stop.clicked.connect(self.stop_current)
        self.btn_test.clicked.connect(self.test_current)
        run_row.addWidget(self.btn_start)
        run_row.addWidget(self.btn_stop)
        run_row.addWidget(self.btn_test)
        left_layout.addLayout(run_row)

        run_all = QHBoxLayout()
        self.btn_start_all = QPushButton("Старт все")
        self.btn_stop_all = QPushButton("Стоп все")
        self.btn_start_all.clicked.connect(self.start_all)
        self.btn_stop_all.clicked.connect(self.stop_all)
        run_all.addWidget(self.btn_start_all)
        run_all.addWidget(self.btn_stop_all)
        left_layout.addLayout(run_all)

        splitter.addWidget(left)

        # right panel
        right = QWidget()
        right_layout = QVBoxLayout(right)
        self.current_profile_label = QLabel("Профиль не выбран")
        self.current_profile_label.setStyleSheet("color:#A855F7; font-size: 13pt; font-weight: bold; padding: 4px;")
        right_layout.addWidget(self.current_profile_label)
        self.editor = ProfileEditor(self)
        right_layout.addWidget(self.editor, 1)
        splitter.addWidget(right)
        splitter.setSizes([320, 880])

        # preview as dockable separate window
        self.preview_label = QLabel("Нет кадра")
        self.preview_label.setAlignment(Qt.AlignCenter)
        self.preview_label.setStyleSheet("background:#06020F; color:#A855F7; border:1px solid #7C3AED;")
        self.preview_label.setMinimumSize(100, 80)
        self.preview_scroll = QScrollArea()
        self.preview_scroll.setWidgetResizable(False)
        self.preview_scroll.setAlignment(Qt.AlignCenter)
        self.preview_scroll.setWidget(self.preview_label)
        self.preview_info = QLabel("")
        self.preview_info.setStyleSheet("color:#C084FC; font-family: Consolas;")
        pv_wrap = QWidget()
        pv_layout = QVBoxLayout(pv_wrap)
        pv_layout.setContentsMargins(4,4,4,4)
        pv_layout.addWidget(self.preview_scroll, 1)
        pv_layout.addWidget(self.preview_info)
        self.preview_dock = QDockWidget("Превью", self)
        self.preview_dock.setObjectName("previewDock")
        self.preview_dock.setWidget(pv_wrap)
        self.preview_dock.setAllowedAreas(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea | Qt.BottomDockWidgetArea | Qt.TopDockWidgetArea)
        self.preview_dock.setFeatures(QDockWidget.DockWidgetClosable | QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable)
        self.addDockWidget(Qt.RightDockWidgetArea, self.preview_dock)
        self.preview_dock.show()

        # menu
        menubar = self.menuBar()
        m_file = menubar.addMenu("Файл")
        act_save = QAction("Сохранить", self); act_save.triggered.connect(self._save_now); m_file.addAction(act_save)
        act_export = QAction("Экспорт профиля (zip)...", self); act_export.triggered.connect(self.export_profile_zip); m_file.addAction(act_export)
        act_open = QAction("Открыть папку программы", self); act_open.triggered.connect(lambda: os.startfile(APP_DIR)); m_file.addAction(act_open)
        m_file.addSeparator()
        act_quit = QAction("Выход", self); act_quit.triggered.connect(self.quit_app); m_file.addAction(act_quit)

        m_view = menubar.addMenu("Вид")
        act_preview = self.preview_dock.toggleViewAction()
        act_preview.setText("Превью")
        m_view.addAction(act_preview)

        m_help = menubar.addMenu("Справка")
        act_help = QAction("Руководство пользователя", self); act_help.triggered.connect(self._show_help); m_help.addAction(act_help)
        act_about = QAction("О программе", self); act_about.triggered.connect(self._about); m_help.addAction(act_about)

        self.statusBar().showMessage("Готово")

    def _build_tray(self):
        self.tray = QSystemTrayIcon(self)
        icon = self.style().standardIcon(QStyle.SP_ComputerIcon)
        self.tray.setIcon(icon)
        self.setWindowIcon(icon)
        menu = QMenu()
        a_show = menu.addAction("Показать"); a_show.triggered.connect(self.show_normal)
        a_start = menu.addAction("Старт все"); a_start.triggered.connect(self.start_all)
        a_stop = menu.addAction("Стоп все"); a_stop.triggered.connect(self.stop_all)
        menu.addSeparator()
        a_quit = menu.addAction("Выход"); a_quit.triggered.connect(self.quit_app)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._tray_activated)
        self.tray.show()

    def _tray_activated(self, reason):
        if reason == QSystemTrayIcon.DoubleClick:
            self.show_normal()
            self.activateWindow()

    # ---------- profiles ----------
    def _refresh_profile_list(self):
        self.profile_list.blockSignals(True)
        self.profile_list.clear()
        for p in self.cfg.profiles:
            item = QListWidgetItem(self._profile_label(p))
            item.setData(Qt.UserRole, p.id)
            self.profile_list.addItem(item)
        self.profile_list.blockSignals(False)

    def _profile_label(self, p: Profile) -> str:
        running = p.id in self.workers
        mark = "[RUN] " if running else "[---] "
        en = "" if p.enabled else " (выкл)"
        return f"{mark}{p.name}{en}"

    def _update_profile_labels(self):
        from PyQt5.QtGui import QColor, QBrush
        for i in range(self.profile_list.count()):
            item = self.profile_list.item(i)
            pid = item.data(Qt.UserRole)
            p = self._find_profile(pid)
            if p:
                item.setText(self._profile_label(p))
                if p.id in self.workers:
                    item.setForeground(QBrush(QColor('#A855F7')))
                else:
                    item.setForeground(QBrush(QColor('#A78BBA')))
        self._update_current_profile_label()

    def _update_current_profile_label(self):
        p = self.current_profile()
        if not p:
            self.current_profile_label.setText("Профиль не выбран")
            return
        running = p.id in self.workers
        state = "ЗАПУЩЕН" if running else "ОСТАНОВЛЕН"
        self.current_profile_label.setText(f"Профиль: {p.name}  |  Статус: {state}  |  Лог ниже относится к этому профилю")

    def _find_profile(self, pid: str) -> Optional[Profile]:
        for p in self.cfg.profiles:
            if p.id == pid:
                return p
        return None

    def current_profile(self) -> Optional[Profile]:
        row = self.profile_list.currentRow()
        if row < 0 or row >= len(self.cfg.profiles):
            return None
        return self.cfg.profiles[row]

    def _on_profile_selected(self, row: int):
        p = self.current_profile()
        self.editor.set_profile(p)
        self._update_current_profile_label()

    def on_profile_edited(self):
        self._update_profile_labels()
        self.schedule_save()

    def add_profile(self):
        p = Profile(name=f"Профиль {len(self.cfg.profiles)+1}")
        folder = ensure_profile_dirs(p)
        p.images_folder = os.path.relpath(folder, APP_DIR)
        self.cfg.profiles.append(p)
        self._refresh_profile_list()
        self.profile_list.setCurrentRow(len(self.cfg.profiles) - 1)
        self.schedule_save()

    def duplicate_profile(self):
        src = self.current_profile()
        if not src:
            return
        data = src.to_dict()
        data["id"] = __import__("uuid").uuid4().hex[:10]
        data["name"] = src.name + " (копия)"
        p = Profile.from_dict(data)
        dst_dir = ensure_profile_dirs(p)
        # copy images
        src_dir = resolve_path(src.images_folder) if src.images_folder else ""
        if src_dir and os.path.isdir(src_dir):
            for fn in os.listdir(src_dir):
                s = os.path.join(src_dir, fn)
                if os.path.isfile(s):
                    __import__("shutil").copy2(s, os.path.join(dst_dir, fn))
        p.images_folder = os.path.relpath(dst_dir, APP_DIR)
        self.cfg.profiles.append(p)
        self._refresh_profile_list()
        self.profile_list.setCurrentRow(len(self.cfg.profiles) - 1)
        self.schedule_save()

    def delete_profile(self):
        p = self.current_profile()
        if not p:
            return
        if p.id in self.workers:
            self._stop_profile(p)
        r = QMessageBox.question(self, "Удаление", f"Удалить профиль '{p.name}'?", QMessageBox.Yes | QMessageBox.No)
        if r != QMessageBox.Yes:
            return
        self.cfg.profiles = [x for x in self.cfg.profiles if x.id != p.id]
        self._refresh_profile_list()
        self.schedule_save()

    # ---------- run/test ----------
    def start_current(self):
        p = self.current_profile()
        if not p:
            return
        self._start_profile(p)

    def stop_current(self):
        p = self.current_profile()
        if not p:
            return
        self._stop_profile(p)

    def start_all(self):
        for p in self.cfg.profiles:
            if p.enabled:
                self._start_profile(p)

    def stop_all(self):
        for pid in list(self.workers.keys()):
            p = self._find_profile(pid)
            if p:
                self._stop_profile(p)
            else:
                w = self.workers.pop(pid, None)
                if w:
                    w.stop(); w.wait(2000)

    def _start_profile(self, p: Profile):
        if p.id in self.workers:
            return
        # sync editor -> profile
        if self.current_profile() and self.current_profile().id == p.id:
            self.editor.apply_to_profile()
        w = MonitorWorker(Profile.from_dict(p.to_dict()))  # snapshot
        w.status.connect(lambda msg, pid=p.id: self._on_worker_status(pid, msg))
        w.frame_ready.connect(lambda frame, pid=p.id: self._on_frame(pid, frame))
        w.match_event.connect(lambda matches, pid=p.id: self._on_match_event(pid, matches))
        w.sound_requested.connect(self._play_sound)
        self.workers[p.id] = w
        w.start()
        self._update_profile_labels()
        self.statusBar().showMessage(f"Запущен: {p.name}")

    def _stop_profile(self, p: Profile):
        w = self.workers.pop(p.id, None)
        if not w:
            return
        w.stop()
        w.wait(3000)
        self._update_profile_labels()
        self.statusBar().showMessage(f"Остановлен: {p.name}")

    def _on_worker_status(self, pid: str, msg: str):
        cur = self.current_profile()
        if cur and cur.id == pid:
            self.editor.append_log(msg)
        # also status bar for active
        if cur and cur.id == pid:
            self.statusBar().showMessage(msg[:180])

    def _on_frame(self, pid: str, frame):
        cur = self.current_profile()
        if not cur or cur.id != pid:
            return
        pix = bgr_to_pixmap(frame)
        self.preview_label.setPixmap(pix)
        self.preview_label.resize(pix.size())

    def _on_match_event(self, pid: str, matches):
        cur = self.current_profile()
        if cur and cur.id == pid:
            self.preview_info.setText(f"Совпадений: {len(matches)} | " + ", ".join(f"{m.template_name}:{m.score:.2f}" for m in matches[:5]))

    def _play_startup_sound(self):
        candidates = [
            os.path.join(APP_DIR, "saund", "privet 1.wav"),
            os.path.join(APP_DIR, "sound", "privet 1.wav"),
            os.path.join(APP_DIR, "saund", "systema 1.wav"),
        ]
        for p in candidates:
            if os.path.exists(p):
                self._play_sound(p, 70)
                return

    def _play_sound(self, path: str, volume: int):
        try:
            self.player.setMedia(QMediaContent(QUrl.fromLocalFile(path)))
            self.player.setVolume(max(0, min(100, int(volume))))
            self.player.play()
        except Exception as e:
            self._log_app(f"Ошибка звука: {e}")

    def test_current(self):
        p = self.current_profile()
        if not p:
            return
        if self.current_profile() and self.current_profile().id == p.id:
            self.editor.apply_to_profile()
        try:
            x1, y1, x2, y2 = p.search_area
            frame = capture_region(x1, y1, x2, y2)
            folder = resolve_path(p.images_folder)
            templates = load_templates(folder)
            matches = find_matches(frame, templates, p.method, p.match_threshold, p.max_matches)
            vis = draw_matches(frame, matches)
            pix = bgr_to_pixmap(vis)
            self.preview_label.setPixmap(pix)
            self.preview_label.resize(pix.size())
            # size dock to roughly match area (bounded)
            w = min(max(pix.width() + 30, 320), 1200)
            h = min(max(pix.height() + 70, 220), 900)
            self.preview_dock.resize(w, h)
            if matches:
                lines = [f"{m.template_name}: {m.score:.3f} @ ({m.x},{m.y})" for m in matches[:20]]
                self.preview_info.setText(f"Найдено: {len(matches)}")
                self.editor.append_log("[ТЕСТ] Совпадения:\n" + "\n".join(lines))
            else:
                self.preview_info.setText("Совпадений не найдено")
                self.editor.append_log(f"[ТЕСТ] Совпадений нет. Шаблонов: {len(templates)}. Область: {p.search_area}")
            self.statusBar().showMessage(f"Тест: {len(matches)} совпадений, шаблонов {len(templates)}")
        except Exception as e:
            QMessageBox.warning(self, "Ошибка теста", str(e))

    # ---------- region picker ----------
    def pick_region(self):
        self._selector = RegionSelector()
        self._selector.region_selected.connect(self._on_region_selected)
        self._selector.cancelled.connect(lambda: self.statusBar().showMessage("Выбор области отменён"))
        self._selector.show()

    def _on_region_selected(self, x1, y1, x2, y2):
        self.editor.set_region(x1, y1, x2, y2)
        self.statusBar().showMessage(f"Область: ({x1},{y1})-({x2},{y2})")

    # ---------- config ----------
    def schedule_save(self):
        self._save_timer.start()

    def _save_now(self):
        try:
            if self.current_profile():
                self.editor.apply_to_profile()
            save_config(self.cfg)
            self.statusBar().showMessage("Конфиг сохранён", 2000)
        except Exception as e:
            self._log_app(f"Ошибка сохранения: {e}")

    # ---------- import/export ----------
    def import_old(self):
        path, _ = QFileDialog.getOpenFileName(self, "Старый bot_tabs_config.json", str(APP_DIR), "JSON (*.json)")
        if not path:
            return
        try:
            imported = import_old_config(path)
            if not imported.profiles:
                QMessageBox.information(self, "Импорт", "Профили не найдены в файле.")
                return
            # append
            existing = {p.name for p in self.cfg.profiles}
            added = 0
            for p in imported.profiles:
                name = p.name
                n = 2
                while p.name in existing:
                    p.name = f"{name} ({n})"; n += 1
                existing.add(p.name)
                self.cfg.profiles.append(p)
                added += 1
            self._refresh_profile_list()
            self.schedule_save()
            QMessageBox.information(self, "Импорт", f"Импортировано профилей: {added}")
        except Exception as e:
            QMessageBox.warning(self, "Ошибка импорта", str(e))

    def export_profile_zip(self):
        p = self.current_profile()
        if not p:
            return
        name = "".join(c for c in p.name if c.isalnum() or c in (" ", "-", "_")).strip() or "profile"
        path, _ = QFileDialog.getSaveFileName(self, "Экспорт профиля", f"{name}.zip", "Zip (*.zip)")
        if not path:
            return
        try:
            folder = resolve_path(p.images_folder)
            with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as z:
                import json
                z.writestr("profile.json", json.dumps(p.to_dict(), ensure_ascii=False, indent=2))
                if folder and os.path.isdir(folder):
                    for fn in os.listdir(folder):
                        full = os.path.join(folder, fn)
                        if os.path.isfile(full):
                            z.write(full, f"images/{fn}")
                # include sound if inside/exists
                snd = resolve_path(p.sound_file)
                if snd and os.path.isfile(snd):
                    z.write(snd, f"sound/{os.path.basename(snd)}")
            QMessageBox.information(self, "Экспорт", f"Профиль сохранён: {path}")
        except Exception as e:
            QMessageBox.warning(self, "Ошибка экспорта", str(e))

    # ---------- misc ----------
    def _log_app(self, msg: str):
        ts = time.strftime("%H:%M:%S")
        line = f"[{ts}] {msg}"
        try:
            self.editor.append_log(line)
        except Exception:
            pass

    def _toggle_matrix_style(self, on: bool):
        if on:
            self._apply_tech_style()
        else:
            self.setStyleSheet("")

    def _apply_tech_style(self):
        self.setStyleSheet("""
            QWidget {
                background: #0D051C;
                color: #E9D5FF;
                font-family: 'Bahnschrift', 'Segoe UI', 'Arial', sans-serif;
                font-size: 12pt;
            }
            QMainWindow, QDialog {
                background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #14082A, stop:0.5 #0D051C, stop:1 #05010D);
            }
            QFrame, QGroupBox {
                border: 1px solid #4C1D95;
                border-radius: 3px;
                margin-top: 12px;
                padding-top: 10px;
                background: rgba(40, 10, 70, 0.45);
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 10px;
                padding: 0 6px;
                color: #A855F7;
                font-weight: 700;
            }
            QLabel {
                color: #E9D5FF;
                background: transparent;
                border: none;
                padding: 2px;
            }
            QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox, QListWidget {
                background: #14092E;
                color: #F3E8FF;
                border: 1px solid #6D28D9;
                border-radius: 3px;
                padding: 6px;
                min-height: 22px;
                selection-background-color: #7C3AED;
                selection-color: #EAF0FF;
                font-family: 'Cascadia Mono', 'Consolas', 'Courier New', monospace;
                font-size: 11pt;
            }
            QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {
                border: 1px solid #A855F7;
                background: #1A0C40;
            }
            QPushButton {
                background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #5B21B6, stop:1 #2A1057);
                color: #D8B4FE;
                border: 1px solid #7C3AED;
                border-radius: 3px;
                padding: 7px 14px;
                font-weight: 700;
                min-height: 20px;
            }
            QPushButton:hover {
                background: #164a31;
                border: 1px solid #A855F7;
                color: #FAF5FF;
            }
            QPushButton:pressed {
                background: #7C3AED;
                color: #EAF0FF;
            }
            QPushButton:disabled {
                color: #8B7AA8;
                border: 1px solid #2E1065;
                background: #08110c;
            }
            QTabWidget::pane {
                border: 1px solid #4C1D95;
                background: #100622;
                top: -1px;
            }
            QTabBar::tab {
                background: #14092E;
                color: #D8B4FE;
                border: 1px solid #4C1D95;
                padding: 8px 12px;
                margin-right: 2px;
                font-weight: 600;
                font-size: 10pt;
                min-width: 72px;
            }
            QTabBar::tab:selected {
                background: #2D125F;
                color: #A855F7;
                border-bottom: 2px solid #A855F7;
            }
            QTabBar::tab:hover { background: #3B1578; }
            QMenuBar {
                background: #110726;
                color: #E9D5FF;
                border-bottom: 1px solid #4C1D95;
                font-size: 11pt;
            }
            QMenuBar::item { padding: 6px 10px; }
            QMenuBar::item:selected { background: #3B1578; }
            QMenu {
                background: #110726;
                color: #E9D5FF;
                border: 1px solid #7C3AED;
                font-size: 11pt;
            }
            QMenu::item { padding: 6px 18px; }
            QMenu::item:selected { background: #3B1578; color: #FAF5FF; }
            QScrollArea { background: #0D051C; border: 1px solid #4C1D95; }
            QScrollBar:vertical { background: #110726; width: 14px; border: 1px solid #4C1D95; }
            QScrollBar::handle:vertical { background: #1a6a40; min-height: 24px; }
            QScrollBar::handle:vertical:hover { background: #7C3AED; }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
            QDockWidget {
                color: #A855F7;
                font-weight: bold;
                font-size: 11pt;
                border: 1px solid #7C3AED;
            }
            QDockWidget::title {
                background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #4C1D95, stop:0.5 #2A1057, stop:1 #110726);
                padding: 8px;
                border-bottom: 1px solid #7C3AED;
            }
            QStatusBar {
                background: #110726;
                color: #D8B4FE;
                border-top: 1px solid #4C1D95;
                font-size: 10pt;
            }
            QCheckBox { color: #E9D5FF; spacing: 8px; }
            QCheckBox::indicator { width: 16px; height: 16px; }
            QCheckBox::indicator:unchecked { border: 1px solid #7C3AED; background: #110726; }
            QCheckBox::indicator:checked { border: 1px solid #A855F7; background: #7C3AED; }
            QSlider::groove:horizontal {
                border: 1px solid #4C1D95;
                height: 8px;
                background: #110726;
            }
            QSlider::handle:horizontal {
                background: #A855F7;
                border: 1px solid #A855F7;
                width: 16px;
                margin: -5px 0;
            }
            QSplitter::handle { background: #4C1D95; }
            QToolTip { background: #110726; color: #F3E8FF; border: 1px solid #7C3AED; font-size: 10pt; }
        """)
        # preview label specific
        if hasattr(self, 'preview_label'):
            self.preview_label.setStyleSheet(
                "background:#06020F; color:#A855F7; border:1px solid #7C3AED; font-family: 'Cascadia Mono','Consolas',monospace; font-size: 12pt;"
            )
        if hasattr(self, 'preview_info'):
            self.preview_info.setStyleSheet("color:#D8B4FE; font-family: 'Cascadia Mono','Consolas',monospace; font-size: 11pt; padding:4px;")

    def _show_help(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("Руководство пользователя — ImageSearchBot 2.0")
        dlg.resize(980, 760)
        layout = QVBoxLayout(dlg)
        view = QPlainTextEdit()
        view.setReadOnly(True)
        view.setPlainText(self._help_text())
        layout.addWidget(view)
        btn = QPushButton("Закрыть")
        btn.clicked.connect(dlg.accept)
        layout.addWidget(btn)
        dlg.exec_()

    def _help_text(self) -> str:
        return r"""ImageSearchBot 2.0 — полное руководство

НАЗНАЧЕНИЕ
Программа мониторит выбранную область экрана и ищет на ней совпадения с картинками-шаблонами (OpenCV template matching). Когда совпадение найдено, бот может проиграть звук и/или отправить уведомление в Telegram.

============================================================
1. СТРУКТУРА ОКНА
============================================================

ЛЕВАЯ ПАНЕЛЬ — «Профили»
- Список профилей. Каждый профиль — отдельная настройка мониторинга (своя область, свои шаблоны, свои действия).
- Метка [RUN] — профиль сейчас запущен.
- Метка [---] — профиль остановлен.
- Запущенные профили подсвечиваются цветом.
- Клик по профилю выбирает его. Все настройки справа и лог относятся к ВЫБРАННОМУ профилю.

Кнопки под списком профилей:
- «Добавить» — создать новый профиль. Автоматически создаётся папка для шаблонов profiles/<Имя профиля>/images.
- «Дублировать» — создать копию выбранного профиля (копируются настройки и файлы шаблонов).
- «Удалить» — удалить выбранный профиль из списка.

Кнопки запуска:
- «Старт» — запустить мониторинг для выбранного профиля.
- «Стоп» — остановить мониторинг выбранного профиля.
- «Тест» — сделать один скриншот области выбранного профиля, выполнить поиск и показать результат в окне «Превью» и в логе. Полезно для проверки без постоянного запуска.
- «Старт все» — запустить все включённые профили.
- «Стоп все» — остановить все запущенные профили.

ВЕРХНЯЯ СТРОКА СПРАВА
- Показывает: какой профиль выбран, его статус (ЗАПУЩЕН/ОСТАНОВЛЕН) и напоминание, что лог относится к выбранному профилю.

ОКНО «ПРЕВЬЮ» (отдельное dock-окно)
- Показывает последний скриншот/результат теста в реальном размере (1:1) выделенной области.
- Найденные совпадения обводятся рамкой и подписываются именем шаблона и score.
- Окно можно закрыть (крестик), открыть обратно через меню Вид → Превью.
- Окно можно отцепить (перетащить за заголовок) и сделать плавающим.
- Окно можно прилепить обратно к основному окну (перетащить к краю).

============================================================
2. МЕНЮ
============================================================

МЕНЮ «Файл»
- «Сохранить» — принудительно сохранить текущие настройки в config.json.
  (Обычно сохранение происходит автоматически с небольшой задержкой после изменений.)
- «Экспорт профиля (zip)...» — сохранить выбранный профиль в zip-архив (настройки + изображения шаблонов + звук, если он есть). Удобно для переноса/резервной копии.
- «Открыть папку программы» — открыть папку E:\Программы\ImageSearchBot в проводнике.
- «Выход» — остановить все профили и закрыть программу.

МЕНЮ «Вид»
- «Превью» — показать/скрыть окно превью.
- «Техно-стиль» — включить/выключить оформление интерфейса.

МЕНЮ «Справка»
- «Руководство пользователя» — это окно.
- «О программе» — краткая информация о версии и путях.

============================================================
3. ВКЛАДКА «Поиск» (настройки профиля)
============================================================

ПОЛЕ «Имя»
- Имя профиля. Используется в списке, в логах и для папки шаблонов (для новых профилей).

ЧЕКБОКС «Включён»
- Если выключен, профиль не запускается кнопкой «Старт все».

ПОЛЕ «Область» (X1, Y1, X2, Y2)
- Координаты прямоугольника экрана, который бот будет скриншотить.
- X1,Y1 — левый верхний угол; X2,Y2 — правый нижний угол.
- Координаты экранные (пиксели).

КНОПКА «Выделить на экране»
- Открывает прозрачный оверлей поверх экрана. Зажмите левую кнопку мыши и выделите нужную область.
- После отпускания кнопки координаты автоматически запишутся в поля X1,Y1,X2,Y2.
- Esc — отмена выбора.

ПОЛЕ «Метод»
- Метод сравнения шаблона:
  - TM_CCOEFF_NORMED — обычно лучший выбор (корреляция).
  - TM_SQDIFF_NORMED — поиск по разнице (чем меньше разница, тем лучше совпадение). В программе это учитывается автоматически.
  - TM_CCORR_NORMED — корреляция.

ПОЛЕ «Порог совпадения»
- Число от 0.01 до 1.00. Чем выше порог, тем строже поиск.
- Рекомендуемо начинать с 0.85–0.95.
- Если бот ничего не находит — снизьте порог.
- Если бот срабатывает ложно — повысьте порог.

ПОЛЕ «Интервал проверки (сек)»
- Как часто делать скриншот и проверку. Например 1.0 = раз в секунду.

ПОЛЕ «Макс. совпадений»
- Ограничение количества совпадений, которые учитываются за один проход.
- -1 = без лимита.

ПОЛЕ «Папка шаблонов»
- Папка с картинками, которые бот ищет на экране.
- Кнопка «Выбрать...» — выбрать папку.
- Кнопка «Открыть» — открыть папку в проводнике.
- Можно положить картинки в папку вручную, затем нажать «Тест» или перейти на вкладку «Шаблоны» и нажать «Обновить».

БЛОК «Лог профиля» (внизу вкладки Поиск)
- Показывает сообщения ТОЛЬКО выбранного профиля: старт/стоп, ошибки, найденные совпадения, результаты теста.
- Кнопка «Очистить лог» — очистить поле лога.

============================================================
4. ВКЛАДКА «Действия»
============================================================

ЗВУК
- «Включить звук» — проигрывать звук при совпадении.
- «Файл звука» — путь к .wav/.mp3/.ogg файлу. Кнопка «...» — выбрать файл.
- «Громкость» — громкость воспроизведения (0–100).
- «Кулдаун звука (сек)» — минимальная пауза между повторами звука, чтобы не спамило.

TELEGRAM
- «Включить Telegram» — отправлять уведомление в Telegram при совпадении.
- Кнопка «Настройки Telegram...» — открывает отдельное окно настроек Telegram.

Окно «Настройки Telegram»:
- «Включить Telegram для этого профиля» — вкл/выкл.
- «Режим»:
  - bot_api — отправка через Telegram Bot API (рекомендуется). Нужны token и chat_id.
  - exe — старый режим: запуск внешнего exe с текстом сообщения.
- «Bot token» — токен бота от @BotFather (пример: 123456:ABCDEF...).
- «Chat ID» — ID чата/пользователя/группы (например 123456789 или -100...).
- «Telegram exe (legacy)» — путь к exe, если используется режим exe.
- «Кулдаун (сек)» — пауза между Telegram-уведомлениями.
- «Текст сообщения» — шаблон текста. Можно использовать переменные:
  {profile} — имя профиля
  {count} — количество совпадений
- «Прикладывать скриншот (Bot API)» — отправлять картинку области вместе с сообщением.
- Кнопка «Тест» — отправить тестовое сообщение с текущими настройками.

============================================================
5. ВКЛАДКА «Шаблоны»
============================================================

- Показывает миниатюры картинок из папки шаблонов выбранного профиля.
- «Обновить» — перечитать папку шаблонов.
- Надпись «Шаблонов: N» — сколько шаблонов найдено.
- Наведите мышь на миниатюру — увидите имя файла и размер.

Как добавить шаблон:
1. Нажмите «Открыть» на вкладке «Поиск» (откроется папка шаблонов профиля).
2. Скопируйте в папку нужные картинки (PNG/JPG/BMP/WEBP). Лучше небольшие точные фрагменты того, что нужно найти на экране.
3. Нажмите «Обновить» на вкладке «Шаблоны» или нажмите «Тест».

Советы по шаблонам:
- Делайте шаблон по размеру искомого элемента (не весь экран).
- Шаблон должен быть из той же области/масштаба, где будет поиск.
- Если элемент меняет вид/цвет — добавьте несколько вариантов шаблонов.
- Избегайте слишком общих картинок (будут ложные срабатывания).

============================================================
6. ГДЕ ЧТО ХРАНИТСЯ
============================================================

Папка программы: E:\Программы\ImageSearchBot
- config.json — настройки всех профилей.
- profiles/<Имя профиля>/images/ — шаблоны профиля.
- saund/ — звуки.
- run.py / launch.bat — запуск.
- build.ps1 — сборка exe (PyInstaller).
- app/ — исходный код.

============================================================
7. БЫСТРЫЙ СТАРТ
============================================================

1. Запустите программу.
2. Нажмите «Добавить» (или выберите существующий профиль).
3. На вкладке «Поиск» нажмите «Выделить на экране» и выделите нужную область.
4. Нажмите «Открыть» и положите в папку картинки-шаблоны.
5. Нажмите «Тест» — проверьте, что в превью подсвечивается нужный объект.
6. При необходимости настройте порог, звук, Telegram.
7. Нажмите «Старт».

============================================================
8. ЕСЛИ ЧТО-ТО НЕ РАБОТАЕТ
============================================================

- Не находит совпадение: проверьте область (кнопка «Тест»), проверьте папку шаблонов, снизьте порог, убедитесь что шаблон соответствует изображению на экране.
- Область «съехала»: проверьте масштаб Windows (DPI). Лучше использовать масштаб 100% или проверить выделение заново.
- Нет звука: проверьте путь к файлу звука, громкость, кулдаун, включён ли чекбокс.
- Telegram не приходит: откройте «Настройки Telegram...» → «Тест», проверьте token/chat_id/интернет.
- Ошибка при запуске: запускайте через launch.bat или командой
  .\.venv\Scripts\python.exe run.py
  и посмотрите текст ошибки.
"""

    def _about(self):
        QMessageBox.information(self, "О программе",
            "ImageSearchBot 2.0\n\n"
            "Мониторинг области экрана по шаблонам изображений.\n"
            "Стек: Python + PyQt5 + OpenCV + mss.\n\n"
            "GitHub: https://github.com/xzgdey-blip/ImageSearchBot")

    def show_normal(self):
        self.show()
        self.setWindowState(self.windowState() & ~Qt.WindowMinimized | Qt.WindowActive)
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event):
        self._save_now()
        if self.cfg.minimize_to_tray and self.tray.isVisible():
            self.hide()
            self.tray.showMessage("ImageSearchBot", "Программа свернута в трей. Выход — через меню трея.", QSystemTrayIcon.Information, 2000)
            event.ignore()
            return
        self.quit_app()
        event.accept()

    def quit_app(self):
        self._save_now()
        self.stop_all()
        self.tray.hide()
        QApplication.quit()
