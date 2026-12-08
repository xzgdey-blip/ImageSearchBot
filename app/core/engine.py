from __future__ import annotations

import os
import time
from typing import List, Optional

import numpy as np
from PyQt5.QtCore import QThread, pyqtSignal

from ..models import Profile, MatchResult
from .capture import capture_region
from .detector import load_templates, find_matches, Template
from .actions import send_telegram_bot_api, send_telegram_exe


class MonitorWorker(QThread):
    status = pyqtSignal(str)
    frame_ready = pyqtSignal(object)          # np.ndarray BGR (with overlays)
    matches_ready = pyqtSignal(object)        # list[MatchResult]
    match_event = pyqtSignal(object)           # list[MatchResult]
    sound_requested = pyqtSignal(str, int)     # path, volume

    def __init__(self, profile: Profile):
        super().__init__()
        self.profile = profile
        self._running = False
        self._templates: List[Template] = []
        self._last_sound = 0.0
        self._last_telegram = 0.0

    def stop(self):
        self._running = False

    def reload_templates(self) -> int:
        folder = self.profile.images_folder
        if folder and not os.path.isabs(folder):
            # resolve relative to app dir
            from ..storage import resolve_path
            folder = resolve_path(folder)
        self._templates = load_templates(folder)
        return len(self._templates)

    def run(self):
        self._running = True
        n = self.reload_templates()
        if n == 0:
            self.status.emit("Нет шаблонов для поиска. Укажите папку с изображениями.")
        else:
            self.status.emit(f"Шаблонов загружено: {n}. Мониторинг запущен.")

        while self._running:
            t0 = time.time()
            try:
                x1, y1, x2, y2 = self.profile.search_area
                frame = capture_region(x1, y1, x2, y2)
                matches = []
                if self._templates:
                    matches = find_matches(
                        frame,
                        self._templates,
                        self.profile.method,
                        self.profile.match_threshold,
                        self.profile.max_matches,
                    )
                # draw overlays for preview
                preview = frame.copy()
                for m in matches:
                    # draw inline to avoid import cycles
                    import cv2
                    cv2.rectangle(preview, (m.x, m.y), (m.x + m.w, m.y + m.h), (0, 220, 0), 2)
                    label = f"{m.template_name} {m.score:.2f}"
                    cv2.putText(preview, label, (m.x, max(12, m.y - 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 220, 0), 1, cv2.LINE_AA)

                self.frame_ready.emit(preview)
                self.matches_ready.emit(matches)

                ts = time.strftime("%H:%M:%S")
                if matches:
                    best = matches[0]
                    self.status.emit(f"[{ts}] Совпадений: {len(matches)} (лучшее: {best.template_name} {best.score:.2f})")
                    self.match_event.emit(matches)
                    self._handle_actions(matches, frame)
                else:
                    self.status.emit(f"[{ts}] Совпадений нет.")
            except Exception as e:
                self.status.emit(f"[{time.strftime('%H:%M:%S')}] Ошибка: {e}")

            # sleep in small chunks so stop() is responsive
            interval = max(0.1, float(self.profile.check_interval))
            elapsed = time.time() - t0
            remaining = interval - elapsed
            while self._running and remaining > 0:
                time.sleep(min(0.1, remaining))
                remaining -= 0.1

        self.status.emit("Мониторинг остановлен.")

    def _handle_actions(self, matches: List[MatchResult], frame: np.ndarray) -> None:
        now = time.time()
        p = self.profile

        # sound
        if p.sound_enabled and p.sound_file:
            sound_path = p.sound_file
            if not os.path.isabs(sound_path):
                from ..storage import resolve_path
                sound_path = resolve_path(sound_path)
            if os.path.exists(sound_path) and (now - self._last_sound) >= float(p.sound_cooldown):
                self.sound_requested.emit(sound_path, int(p.sound_volume))
                self._last_sound = now

        # telegram
        if p.telegram_enabled and (now - self._last_telegram) >= float(p.telegram_cooldown):
            text = p.telegram_message.format(profile=p.name, count=len(matches))
            ok = False
            detail = ""
            if p.telegram_mode == "bot_api":
                shot = frame if p.send_screenshot else None
                ok, detail = send_telegram_bot_api(p.telegram_bot_token, p.telegram_chat_id, text, shot)
            else:
                exe = p.telegram_exe
                if exe and not os.path.isabs(exe):
                    from ..storage import resolve_path
                    exe = resolve_path(exe)
                ok, detail = send_telegram_exe(exe, text)
            if ok:
                self._last_telegram = now
                self.status.emit(f"Telegram: отправлено ({p.telegram_mode}).")
            else:
                self.status.emit(f"Telegram ошибка: {detail}")
