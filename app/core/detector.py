from __future__ import annotations

import os
from dataclasses import dataclass
from typing import List, Tuple

import cv2
import numpy as np

from ..models import MatchResult

METHODS = {
    "TM_CCOEFF_NORMED": cv2.TM_CCOEFF_NORMED,
    "TM_SQDIFF_NORMED": cv2.TM_SQDIFF_NORMED,
    "TM_CCORR_NORMED": cv2.TM_CCORR_NORMED,
}

IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".bmp", ".webp")


@dataclass
class Template:
    name: str
    path: str
    image: np.ndarray  # BGR


def load_templates(folder: str) -> List[Template]:
    templates: List[Template] = []
    if not folder or not os.path.isdir(folder):
        return templates
    for fn in sorted(os.listdir(folder)):
        full = os.path.join(folder, fn)
        if not os.path.isfile(full):
            continue
        if not fn.lower().endswith(IMAGE_EXTS):
            continue
        try:
            data = np.fromfile(full, dtype=np.uint8)  # unicode-safe path
            img = cv2.imdecode(data, cv2.IMREAD_COLOR)
            if img is None:
                continue
            templates.append(Template(name=fn, path=full, image=img))
        except Exception:
            continue
    return templates


def _nms(points: List[Tuple[int, int, float]], tw: int, th: int, min_dist: int) -> List[Tuple[int, int, float]]:
    """Simple non-maximum suppression by distance."""
    if not points:
        return []
    # points sorted by score desc (confidence)
    picked: List[Tuple[int, int, float]] = []
    dist2 = (min_dist if min_dist > 0 else max(4, min(tw, th) // 2)) ** 2
    for x, y, score in points:
        ok = True
        for px, py, _ in picked:
            if (x - px) * (x - px) + (y - py) * (y - py) < dist2:
                ok = False
                break
        if ok:
            picked.append((x, y, score))
    return picked


def find_matches(
    screenshot_bgr: np.ndarray,
    templates: List[Template],
    method_name: str,
    threshold: float,
    max_matches: int = -1,
) -> List[MatchResult]:
    method = METHODS.get(method_name, cv2.TM_CCOEFF_NORMED)
    is_sqdiff = method == cv2.TM_SQDIFF_NORMED
    results: List[MatchResult] = []
    limit = max_matches if max_matches and max_matches > 0 else 500

    for tpl in templates:
        th, tw = tpl.image.shape[:2]
        sh, sw = screenshot_bgr.shape[:2]
        if th > sh or tw > sw:
            continue
        res = cv2.matchTemplate(screenshot_bgr, tpl.image, method)

        if is_sqdiff:
            # lower = better. confidence = 1 - res
            mask = res <= (1.0 - float(threshold))
            ys, xs = np.where(mask)
            candidates = [(int(x), int(y), float(1.0 - res[y, x])) for x, y in zip(xs, ys)]
        else:
            mask = res >= float(threshold)
            ys, xs = np.where(mask)
            candidates = [(int(x), int(y), float(res[y, x])) for x, y in zip(xs, ys)]

        # sort by confidence desc
        candidates.sort(key=lambda t: t[2], reverse=True)
        # NMS to avoid flood of overlapping hits
        candidates = _nms(candidates, tw, th, min_dist=max(4, min(tw, th) // 3))
        candidates = candidates[:limit]

        for x, y, conf in candidates:
            results.append(MatchResult(template_name=tpl.name, score=conf, x=x, y=y, w=tw, h=th))

    # global sort by confidence
    results.sort(key=lambda r: r.score, reverse=True)
    if max_matches and max_matches > 0:
        results = results[:max_matches]
    return results


def draw_matches(image_bgr: np.ndarray, matches: List[MatchResult]) -> np.ndarray:
    out = image_bgr.copy()
    for m in matches:
        cv2.rectangle(out, (m.x, m.y), (m.x + m.w, m.y + m.h), (0, 220, 0), 2)
        label = f"{m.template_name} {m.score:.2f}"
        (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.45, 1)
        y = max(m.y - 4, th + 4)
        cv2.rectangle(out, (m.x, y - th - 4), (m.x + tw + 4, y + 2), (0, 180, 0), -1)
        cv2.putText(out, label, (m.x + 2, y - 2), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 0), 1, cv2.LINE_AA)
    return out
