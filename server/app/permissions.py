"""Permisos delegados a un navegador dentro de una campaña."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import TypedDict

from fastapi import Response
from starlette.requests import HTTPConnection

from . import config
from .state import Role

COOKIE_NAME = "ttrpg_private_dice"  # Mantiene la identidad ya usada por dados privados.
KEYS = ("scenes", "navigate", "maps", "objects", "camera", "invite", "library", "deleteCampaign")


class Grant(TypedDict):
    name: str
    permissions: list[str]


_campaigns: dict[Path, dict[str, Grant]] = {}


def ensure_cookie(request: HTTPConnection, response: Response) -> str:
    value = request.cookies.get(COOKIE_NAME) or secrets.token_urlsafe(32)
    response.set_cookie(
        COOKIE_NAME, value, max_age=365 * 24 * 3600, httponly=True,
        samesite="strict", secure=request.url.scheme in ("https", "wss"),
    )
    response.headers["Cache-Control"] = "no-store"
    return value


def member_id(campaign_id: str, cookie: str) -> str:
    return hmac.new(cookie.encode(), campaign_id.encode(), hashlib.sha256).hexdigest()


def _path(campaign_id: str) -> Path:
    return config.DATA_DIR / "permissions" / f"{campaign_id}.json"


def records(campaign_id: str) -> dict[str, Grant]:
    path = _path(campaign_id)
    if path not in _campaigns:
        try:
            _campaigns[path] = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            _campaigns[path] = {}
    return _campaigns[path]


def effective(campaign_id: str, role: Role, cookie: str | None) -> list[str]:
    if role == "dm":
        return list(KEYS)
    grant = records(campaign_id).get(member_id(campaign_id, cookie)) if cookie else None
    return grant["permissions"] if grant else []


def can(campaign_id: str, role: Role, cookie: str | None, permission: str) -> bool:
    return permission in effective(campaign_id, role, cookie)


def set_grants(campaign_id: str, member: str, name: str, keys: list[str]) -> None:
    path = _path(campaign_id)
    current = records(campaign_id)
    updated = current.copy()
    if keys:
        updated[member] = {"name": name, "permissions": [key for key in KEYS if key in keys]}
    else:
        updated.pop(member, None)
    if updated == current:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    # Un error de disco conserva tanto el archivo anterior como el estado en memoria.
    with NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        tmp_path = Path(temp.name)
    try:
        tmp_path.write_text(json.dumps(updated, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp_path, path)
    finally:
        tmp_path.unlink(missing_ok=True)
    _campaigns[path] = updated


def forget_campaign(campaign_id: str) -> None:
    path = _path(campaign_id)
    path.unlink(missing_ok=True)
    _campaigns.pop(path, None)
