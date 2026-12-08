from __future__ import annotations

import json
import os
import subprocess
import urllib.request
import urllib.parse
from typing import Optional


def send_telegram_bot_api(
    token: str,
    chat_id: str,
    text: str,
    screenshot_bgr=None,
    timeout: int = 15,
) -> tuple[bool, str]:
    """Send message (and optionally photo) via Telegram Bot API. Returns (ok, detail)."""
    if not token or not chat_id:
        return False, "Не задан token/chat_id"
    base = f"https://api.telegram.org/bot{token}"
    try:
        if screenshot_bgr is not None:
            # sendPhoto with multipart/form-data
            import cv2

            ok, buf = cv2.imencode(".jpg", screenshot_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
            if not ok:
                return send_telegram_bot_api(token, chat_id, text, None, timeout)
            boundary = "----ImageSearchBotBoundary"
            body = b""
            def add_field(name: str, value: str):
                nonlocal body
                body += f"--{boundary}\r\n".encode()
                body += f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode()
                body += value.encode("utf-8") + b"\r\n"
            add_field("chat_id", chat_id)
            add_field("caption", text)
            body += f"--{boundary}\r\n".encode()
            body += b'Content-Disposition: form-data; name="photo"; filename="match.jpg"\r\n'
            body += b"Content-Type: image/jpeg\r\n\r\n"
            body += buf.tobytes() + b"\r\n"
            body += f"--{boundary}--\r\n".encode()
            req = urllib.request.Request(
                base + "/sendPhoto",
                data=body,
                headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
                method="POST",
            )
        else:
            payload = urllib.parse.urlencode({"chat_id": chat_id, "text": text}).encode()
            req = urllib.request.Request(base + "/sendMessage", data=payload, method="POST")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        data = json.loads(raw)
        if data.get("ok"):
            return True, "ok"
        return False, str(data)
    except Exception as e:
        return False, str(e)


def send_telegram_exe(exe_path: str, message: str) -> tuple[bool, str]:
    if not exe_path or not os.path.exists(exe_path):
        return False, f"Exe не найден: {exe_path}"
    try:
        subprocess.Popen([exe_path, message], cwd=os.path.dirname(exe_path) or None)
        return True, "ok"
    except Exception as e:
        return False, str(e)
