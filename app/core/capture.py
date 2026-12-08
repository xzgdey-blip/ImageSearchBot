from __future__ import annotations

import threading
import numpy as np
import mss

_local = threading.local()


def _sct():
    sct = getattr(_local, "sct", None)
    if sct is None:
        sct = mss.mss()
        _local.sct = sct
    return sct


def capture_region(x1: int, y1: int, x2: int, y2: int) -> np.ndarray:
    """Capture screen region (x1,y1,x2,y2) and return BGR numpy array."""
    left = int(min(x1, x2))
    top = int(min(y1, y2))
    width = int(abs(x2 - x1))
    height = int(abs(y2 - y1))
    if width <= 0 or height <= 0:
        raise ValueError("Область захвата пустая")
    bbox = {"left": left, "top": top, "width": width, "height": height}
    shot = _sct().grab(bbox)
    # mss returns BGRA
    img = np.array(shot, dtype=np.uint8)
    return img[:, :, :3].copy()


def capture_full_virtual() -> np.ndarray:
    """Capture full virtual screen (all monitors)."""
    sct = _sct()
    mon = sct.monitors[0]  # virtual bounding box of all monitors
    shot = sct.grab(mon)
    img = np.array(shot, dtype=np.uint8)
    return img[:, :, :3].copy()


def get_virtual_bounds() -> dict:
    sct = _sct()
    return dict(sct.monitors[0])
