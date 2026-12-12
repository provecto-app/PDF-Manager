# -*- coding: utf-8 -*-
"""updates.py — ¿Hay una versión nueva? Pregunta solo a GitHub (la última release publicada) y solo el número de
versión: no se envía nada del usuario. Como mucho una vez al día, nunca en modo sin conexión, y no cuando la app
viene de la Microsoft Store (allí se actualiza sola). La descarga la hace el usuario desde su navegador."""
import json
import re
import sys
import time

import appinfo
import net
import theme

LATEST_URL = "https://api.github.com/repos/provecto-app/PDF-Manager/releases/latest"
CHECK_EVERY = 24 * 3600


def _config() -> dict:
    try:
        return json.loads(theme.CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save(**values) -> None:
    data = _config()
    data.update(values)
    try:
        theme.CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
        theme.CONFIG_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


def parse_version(text: str) -> tuple:
    """«v1.2.0», «1.2» → (1, 2, 0). Lo que no sean números se ignora."""
    nums = [int(n) for n in re.findall(r"\d+", text or "")[:4]]
    return tuple(nums + [0] * (3 - len(nums))) if nums else ()


def from_store() -> bool:
    return "\\WindowsApps\\" in (sys.executable or "")


def should_check(force: bool = False) -> bool:
    if not getattr(sys, "frozen", False) or from_store() or net.is_offline():
        return False
    return force or time.time() - float(_config().get("update_last_check") or 0) >= CHECK_EVERY


def check(force: bool = False) -> dict | None:
    """{"version", "url"} si hay una versión más nueva que esta (y no se ha saltado); si no, None.
    Sin conexión o con cualquier fallo, None en silencio: no es algo por lo que molestar al usuario."""
    if not should_check(force):
        return None
    try:
        data = net.get_json(LATEST_URL, "github", timeout=10)
    except net.NetError:
        return None
    _save(update_last_check=time.time())
    tag = str(data.get("tag_name") or "")
    url = str(data.get("html_url") or "")
    if data.get("draft") or data.get("prerelease") or not url.startswith(appinfo.REPO_URL + "/releases/"):
        return None
    if parse_version(tag) <= parse_version(appinfo.APP_VERSION):
        return None
    if tag == _config().get("update_skip"):
        return None
    return {"version": tag.lstrip("vV"), "tag": tag, "url": url}


def skip(tag: str) -> None:
    _save(update_skip=tag)
