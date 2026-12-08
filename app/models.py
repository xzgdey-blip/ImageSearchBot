from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import List, Optional, Tuple
import uuid


def _uid() -> str:
    return uuid.uuid4().hex[:10]


@dataclass
class MatchResult:
    template_name: str
    score: float
    x: int
    y: int
    w: int
    h: int


@dataclass
class Profile:
    id: str = field(default_factory=_uid)
    name: str = "Новый профиль"
    enabled: bool = True
    images_folder: str = ""  # relative to profiles/<id>/images or absolute
    search_area: Tuple[int, int, int, int] = (0, 0, 400, 400)  # x1,y1,x2,y2 (screen coords)
    match_threshold: float = 0.9
    check_interval: float = 1.0
    max_matches: int = -1
    method: str = "TM_CCOEFF_NORMED"  # TM_CCOEFF_NORMED | TM_SQDIFF_NORMED | TM_CCORR_NORMED
    sound_enabled: bool = True
    sound_file: str = ""
    sound_volume: int = 70
    sound_cooldown: float = 5.0
    telegram_enabled: bool = False
    telegram_mode: str = "bot_api"  # bot_api | exe
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    telegram_exe: str = ""
    telegram_cooldown: float = 10.0
    telegram_message: str = "Найдено совпадение: {profile} ({count})"
    send_screenshot: bool = True

    def to_dict(self) -> dict:
        d = asdict(self)
        d["search_area"] = list(self.search_area)
        return d

    @staticmethod
    def from_dict(data: dict) -> "Profile":
        p = Profile()
        for k, v in data.items():
            if not hasattr(p, k):
                continue
            if k == "search_area" and isinstance(v, (list, tuple)) and len(v) == 4:
                setattr(p, k, tuple(int(x) for x in v))
            else:
                setattr(p, k, v)
        return p


@dataclass
class AppConfig:
    version: int = 2
    profiles: List[Profile] = field(default_factory=list)
    window_geometry: Optional[dict] = None
    minimize_to_tray: bool = True
    start_minimized: bool = False
    global_hotkey: str = "ctrl+alt+s"

    def to_dict(self) -> dict:
        return {
            "version": self.version,
            "profiles": [p.to_dict() for p in self.profiles],
            "window_geometry": self.window_geometry,
            "minimize_to_tray": self.minimize_to_tray,
            "start_minimized": self.start_minimized,
            "global_hotkey": self.global_hotkey,
        }

    @staticmethod
    def from_dict(data: dict) -> "AppConfig":
        cfg = AppConfig()
        cfg.version = int(data.get("version", 2))
        cfg.profiles = [Profile.from_dict(p) for p in data.get("profiles", [])]
        cfg.window_geometry = data.get("window_geometry")
        cfg.minimize_to_tray = bool(data.get("minimize_to_tray", True))
        cfg.start_minimized = bool(data.get("start_minimized", False))
        cfg.global_hotkey = str(data.get("global_hotkey", "ctrl+alt+s"))
        return cfg
