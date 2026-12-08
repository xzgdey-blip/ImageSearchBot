from __future__ import annotations

import json
import os
import shutil
import uuid
from typing import Optional

from .models import AppConfig, Profile

import sys

def _app_dir() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def _bundle_dir() -> str:
    if getattr(sys, "frozen", False):
        return getattr(sys, "_MEIPASS", _app_dir())
    return _app_dir()

APP_DIR = _app_dir()
BUNDLE_DIR = _bundle_dir()
CONFIG_PATH = os.path.join(APP_DIR, "config.json")
PROFILES_DIR = os.path.join(APP_DIR, "profiles")
LOGS_DIR = os.path.join(APP_DIR, "logs")


def _copy_tree_missing(src: str, dst: str) -> None:
    if not os.path.isdir(src):
        return
    os.makedirs(dst, exist_ok=True)
    for root, dirs, files in os.walk(src):
        rel = os.path.relpath(root, src)
        target_root = dst if rel == '.' else os.path.join(dst, rel)
        os.makedirs(target_root, exist_ok=True)
        for fn in files:
            s = os.path.join(root, fn)
            d = os.path.join(target_root, fn)
            if not os.path.exists(d):
                shutil.copy2(s, d)


def ensure_dirs() -> None:
    os.makedirs(PROFILES_DIR, exist_ok=True)
    os.makedirs(LOGS_DIR, exist_ok=True)
    # When running as bundled exe, seed default sounds/profiles/config next to exe
    if getattr(sys, "frozen", False):
        for name in ("saund", "sound", "profiles"):
            src = os.path.join(BUNDLE_DIR, name)
            dst = os.path.join(APP_DIR, name)
            _copy_tree_missing(src, dst)
        bundled_cfg = os.path.join(BUNDLE_DIR, "config.json")
        if os.path.exists(bundled_cfg) and not os.path.exists(CONFIG_PATH):
            shutil.copy2(bundled_cfg, CONFIG_PATH)


def _atomic_write(path: str, data: str) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(data)
    os.replace(tmp, path)


def load_config() -> AppConfig:
    ensure_dirs()
    if not os.path.exists(CONFIG_PATH):
        return AppConfig(profiles=[])
    with open(CONFIG_PATH, "r", encoding="utf-8-sig") as f:
        data = json.load(f)
    # handle legacy list format
    if isinstance(data, list):
        return migrate_legacy(data)
    return AppConfig.from_dict(data)


def save_config(cfg: AppConfig) -> None:
    ensure_dirs()
    _atomic_write(CONFIG_PATH, json.dumps(cfg.to_dict(), indent=2, ensure_ascii=False))


def profile_images_dir(profile: Profile) -> str:
    """Return the effective images folder for a profile."""
    p = profile.images_folder
    if not p:
        return os.path.join(PROFILES_DIR, profile.id, "images")
    if os.path.isabs(p):
        return p
    # relative to APP_DIR
    return os.path.normpath(os.path.join(APP_DIR, p))


def _safe_name(name: str) -> str:
    bad = '<>:"/\\|?*'
    s = ''.join('_' if c in bad else c for c in (name or '').strip()).strip('. ').strip()
    return s or 'profile'


def profile_dir_name(profile: Profile) -> str:
    # Prefer human-readable folder name; fallback to id for uniqueness
    base = _safe_name(profile.name)
    candidate = os.path.join(PROFILES_DIR, base)
    # if another profile already uses this folder, add short id
    if os.path.exists(candidate):
        # check if it's already this profile's folder
        marker = os.path.join(candidate, '.profile_id')
        if os.path.exists(marker):
            try:
                if open(marker,'r',encoding='utf-8').read().strip() != profile.id:
                    base = f"{base}_{profile.id[:4]}"
            except Exception:
                base = f"{base}_{profile.id[:4]}"
        else:
            # legacy/id folder may exist; only disambiguate if different profile's images_folder points here
            pass
    return base


def ensure_profile_dirs(profile: Profile) -> str:
    # If profile already has a valid images folder, keep it
    if profile.images_folder:
        cur = profile.images_folder
        cur_abs = cur if os.path.isabs(cur) else os.path.normpath(os.path.join(APP_DIR, cur))
        if os.path.isdir(cur_abs):
            return cur_abs
    d = os.path.join(PROFILES_DIR, profile_dir_name(profile), "images")
    os.makedirs(d, exist_ok=True)
    # write marker
    try:
        with open(os.path.join(os.path.dirname(d), '.profile_id'), 'w', encoding='utf-8') as f:
            f.write(profile.id)
    except Exception:
        pass
    return d


def resolve_path(value: str) -> str:
    if not value:
        return value
    value = str(value)
    if os.path.isabs(value):
        return os.path.normpath(value)
    return os.path.normpath(os.path.join(APP_DIR, value))


def migrate_legacy(old_list: list, source_dir: Optional[str] = None) -> AppConfig:
    """Migrate old bot_tabs_config.json (list of {name, settings})."""
    cfg = AppConfig()
    for item in old_list:
        name = item.get("name", "Профиль")
        s = item.get("settings", {})
        p = Profile(name=name)
        p.search_area = tuple(s.get("search_area", [0, 0, 400, 400]))
        p.match_threshold = float(s.get("match_threshold", 0.9))
        p.check_interval = float(s.get("check_interval", 1.0))
        p.max_matches = int(s.get("max_matches", -1))
        p.method = str(s.get("method", "TM_CCOEFF_NORMED"))
        p.sound_file = _migrate_old_path(s.get("sound_file", ""), source_dir)
        p.sound_volume = int(s.get("sound_volume", 70))
        p.telegram_exe = _migrate_old_path(s.get("telegram_bot", ""), source_dir)
        p.telegram_enabled = bool(s.get("telegram_bot")) and os.path.exists(_migrate_old_path(s.get("telegram_bot", ""), source_dir))
        p.images_folder = _migrate_old_path(s.get("images_folder", ""), source_dir)
        p.sound_cooldown = float(s.get("sound_cooldown", 5.0))
        p.telegram_cooldown = float(s.get("telegram_cooldown", 10.0))
        # copy images into profile dir if source exists
        ensure_profile_dirs(p)
        src_images = p.images_folder
        if src_images and os.path.isdir(src_images):
            dst = os.path.join(PROFILES_DIR, p.id, "images")
            for fn in os.listdir(src_images):
                srcf = os.path.join(src_images, fn)
                if os.path.isfile(srcf):
                    shutil.copy2(srcf, os.path.join(dst, fn))
            p.images_folder = os.path.relpath(dst, APP_DIR)
        cfg.profiles.append(p)
    return cfg


def _migrate_old_path(value: str, source_dir: Optional[str]) -> str:
    if not value:
        return ""
    value = str(value).replace("\\", "/")
    if os.path.isabs(value) and os.path.exists(value):
        return os.path.normpath(value)
    if source_dir:
        cand = os.path.join(source_dir, value)
        if os.path.exists(cand):
            return os.path.normpath(cand)
    # try relative to APP_DIR
    cand = os.path.join(APP_DIR, value)
    if os.path.exists(cand):
        return os.path.normpath(cand)
    return value


def import_old_config(old_config_path: str) -> AppConfig:
    """Load old config and migrate, copying assets."""
    source_dir = os.path.dirname(os.path.abspath(old_config_path))
    with open(old_config_path, "r", encoding="utf-8-sig") as f:
        data = json.load(f)
    if isinstance(data, list):
        return migrate_legacy(data, source_dir=source_dir)
    return AppConfig.from_dict(data)
