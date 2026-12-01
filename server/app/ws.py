"""WebSocket: salas por campaña, snapshot al conectar, dispatch de ops."""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from fastapi import WebSocket

from . import db, dice, ops
from .state import AppState, Role, state
from .undo import undo_manager

log = logging.getLogger("ws")
DICE_COOKIE = "ttrpg_private_dice"


@dataclass
class Connection:
    ws: WebSocket
    campaign_id: str
    client_id: str
    name: str
    role: Role
    visible: bool = True
    cursor: tuple[float, float] | None = None
    extra: dict[str, Any] = field(default_factory=dict)
    dice_cookie: str = field(default_factory=lambda: uuid.uuid4().hex)

    @property
    def dice_owner(self) -> tuple[str, str, str]:
        return self.client_id, self.role, self.dice_cookie


class Room:
    def __init__(self) -> None:
        self.conns: list[Connection] = []
        self.seq = 0
        self.dice_rolls: deque[dict[str, Any]] = deque(maxlen=dice.HISTORY_LIMIT)
        self.private_dice: dict[tuple[str, str, str], deque[dict[str, Any]]] = {}
        self.dice_lock = asyncio.Lock()
        self.dice_colors: dict[str, str] = {}

    def next_seq(self) -> int:
        self.seq += 1
        return self.seq

    def visible_rolls(self, conn: Connection) -> list[dict[str, Any]]:
        rolls = [*self.dice_rolls, *self.private_dice.get(conn.dice_owner, ())]
        return sorted(rolls, key=lambda r: r["createdAt"])[-dice.HISTORY_LIMIT:]

    def dice_color(self, client_id: str) -> str:
        if client_id not in self.dice_colors:
            index = len(self.dice_colors)
            color = dice.player_color(index)
            while color in self.dice_colors.values():
                index += 1
                color = dice.player_color(index)
            self.dice_colors[client_id] = color
        return self.dice_colors[client_id]


rooms: dict[str, Room] = {}


def get_room(campaign_id: str) -> Room:
    if campaign_id not in rooms:
        rooms[campaign_id] = Room()
    return rooms[campaign_id]


async def send(conn: Connection, msg: dict[str, Any]) -> None:
    await conn.ws.send_text(json.dumps(msg))


async def broadcast(room: Room, msg: dict[str, Any]) -> None:
    dead: list[Connection] = []
    text = json.dumps(msg)
    for conn in room.conns:
        try:
            await conn.ws.send_text(text)
        except Exception:  # noqa: BLE001
            dead.append(conn)
    for conn in dead:
        if conn in room.conns:
            room.conns.remove(conn)


def presence_list(room: Room) -> list[dict[str, Any]]:
    seen: dict[str, dict[str, Any]] = {}
    for c in room.conns:
        user = seen.setdefault(c.client_id, {
            "clientId": c.client_id,
            "name": c.name,
            "role": c.role,
            "cursor": c.cursor,
            "visibleTabs": 0,
        })
        user["visibleTabs"] += int(c.visible)
    return list(seen.values())


def _object_json(obj: db.SceneObject) -> dict[str, Any]:
    return {
        "id": obj.id,
        "type": obj.type,
        "z": obj.z_index,
        "owner": obj.owner,
        "data": json.loads(obj.data_json),
    }


def _scene_summary(s: db.Scene) -> dict[str, Any]:
    return {"id": s.id, "name": s.name, "isActive": s.is_active}


def _scene_details(scene: db.Scene) -> dict[str, Any]:
    grid = json.loads(scene.grid_config_json)
    links = grid.pop("sceneLinks", {})
    return {
        "id": scene.id, "name": scene.name, "grid": grid,
        "backgroundAssetId": scene.background_asset_id, "links": links,
    }


def build_snapshot(conn: Connection) -> dict[str, Any]:
    scene = state.active_scene(conn.campaign_id)
    if scene is None:
        raise ops.OpError("la campaña no tiene escena activa")
    campaign = state.campaigns[conn.campaign_id]
    assets = [a for a in state.assets.values() if a.campaign_id == conn.campaign_id]
    characters = [
        c for c in state.characters.values() if c.campaign_id == conn.campaign_id
    ]
    variants = [
        v
        for v in state.variants.values()
        if state.characters.get(v.character_id)
        and state.characters[v.character_id].campaign_id == conn.campaign_id
    ]
    return {
        "type": "scene.snapshot",
        "serverTime": time.time(),
        "you": {"clientId": conn.client_id, "name": conn.name, "role": conn.role},
        "campaign": {"id": campaign.id, "name": campaign.name},
        "scene": _scene_details(scene),
        "scenes": [
            _scene_summary(s) for s in state.campaign_scenes(conn.campaign_id)
        ],
        "objects": [_object_json(o) for o in state.scene_objects(scene.id)],
        "users": presence_list(get_room(conn.campaign_id)),
        "diceRolls": [dice.roll_for_client(roll, conn.client_id)
                      for roll in get_room(conn.campaign_id).visible_rolls(conn)],
        "library": {
            "assets": [
                {
                    "id": a.id,
                    "filename": a.filename,
                    "kind": a.kind,
                    "uploadedBy": a.uploaded_by,
                }
                for a in assets
            ],
            "characters": [{"id": c.id, "name": c.name} for c in characters],
            "variants": [
                {
                    "id": v.id,
                    "characterId": v.character_id,
                    "assetId": v.asset_id,
                    "label": v.label,
                    "sizeCells": v.size_cells,
                }
                for v in variants
            ],
        },
    }


async def broadcast_library(campaign_id: str) -> None:
    """Avisa a la sala que la biblioteca cambió (upload/variantes vía REST)."""
    room = rooms.get(campaign_id)
    if room is None:
        return
    assets = [a for a in state.assets.values() if a.campaign_id == campaign_id]
    characters = [c for c in state.characters.values() if c.campaign_id == campaign_id]
    variants = [
        v
        for v in state.variants.values()
        if state.characters.get(v.character_id)
        and state.characters[v.character_id].campaign_id == campaign_id
    ]
    await broadcast(
        room,
        {
            "type": "library.update",
            "library": {
                "assets": [
                    {
                        "id": a.id,
                        "filename": a.filename,
                        "kind": a.kind,
                        "uploadedBy": a.uploaded_by,
                    }
                    for a in assets
                ],
                "characters": [{"id": c.id, "name": c.name} for c in characters],
                "variants": [
                    {
                        "id": v.id,
                        "characterId": v.character_id,
                        "assetId": v.asset_id,
                        "label": v.label,
                        "sizeCells": v.size_cells,
                    }
                    for v in variants
                ],
            },
        },
    )


def _player_url(conn: Connection) -> str | None:
    if state.tunnel_url is None:
        return None
    campaign = state.campaigns.get(conn.campaign_id)
    if campaign is None:
        return state.tunnel_url
    return f"{state.tunnel_url}/j/{campaign.player_token}"


async def broadcast_tunnel_url(url: str | None) -> None:
    state.tunnel_url = url
    for room in rooms.values():
        for conn in room.conns:
            if conn.role == "dm":
                try:
                    await send(conn, {"type": "tunnel.url", "url": _player_url(conn)})
                except Exception:  # noqa: BLE001
                    pass


async def handle_connection(ws: WebSocket, token: str, name: str, client_id: str, visible: bool) -> None:
    resolved = state.resolve_token(token)
    if resolved is None:
        await ws.close(code=4401)
        return
    campaign_id, role = resolved
    scene = state.active_scene(campaign_id)
    if scene is None:
        await ws.close(code=4409)
        return

    await ws.accept()
    conn = Connection(ws=ws, campaign_id=campaign_id, client_id=client_id, name=name, role=role, visible=visible)
    if cookie := ws.cookies.get(DICE_COOKIE):
        conn.dice_cookie = cookie
    room = get_room(campaign_id)
    room.conns.append(conn)
    try:
        await send(conn, build_snapshot(conn))
        if role == "dm":
            await send(conn, {"type": "tunnel.url", "url": _player_url(conn)})
        await broadcast(
            room,
            {"type": "presence", "users": presence_list(room)},
        )

        while True:
            raw = await ws.receive_text()
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue
            # Re-resolver la escena activa en cada mensaje: el DM pudo haber
            # cambiado de escena desde que se abrió esta conexión (si no, las
            # ops se validan/aplican contra la escena vieja).
            current = state.active_scene(campaign_id)
            if current is None:
                continue
            await dispatch(conn, room, current, msg)
    except Exception:  # noqa: BLE001 — desconexión o error de red
        pass
    finally:
        if conn in room.conns:
            room.conns.remove(conn)
        try:
            await broadcast(room, {"type": "presence", "users": presence_list(room)})
        except Exception:  # noqa: BLE001
            pass


async def dispatch(
    conn: Connection, room: Room, scene: db.Scene, msg: dict[str, Any]
) -> None:
    op_type = msg.get("type", "")
    payload = msg.get("payload") or {}
    op_id = msg.get("opId")

    if op_type == "heartbeat":
        await send(conn, {"type": "heartbeat", "serverTime": time.time(), "sentAt": msg.get("sentAt")})
        return

    # ---- efímeras: no persisten ni entran al undo -----------------------
    if op_type == "dice.roll":
        await handle_dice_roll(conn, room, payload, op_id)
        return
    if op_type == "cursor.move":
        conn.cursor = (payload.get("x", 0), payload.get("y", 0))
        await broadcast(
            room,
            {
                "type": "presence.cursor",
                "clientId": conn.client_id,
                "x": conn.cursor[0],
                "y": conn.cursor[1],
            },
        )
        return
    if op_type == "ping":
        await broadcast(
            room,
            {
                "type": "ping",
                "clientId": conn.client_id,
                "name": conn.name,
                "x": payload.get("x", 0),
                "y": payload.get("y", 0),
            },
        )
        return
    if op_type == "presence.visibility":
        visible = payload.get("visible") if isinstance(payload, dict) else None
        if isinstance(visible, bool) and conn.visible != visible:
            conn.visible = visible
            await broadcast(room, {"type": "presence", "users": presence_list(room)})
        return
    if op_type == "presence.rename":
        for tab in room.conns:
            if tab.client_id == conn.client_id:
                tab.name = str(payload.get("name", ""))[:32] or "Anónimo"
        await broadcast(room, {"type": "presence", "users": presence_list(room)})
        return
    if op_type == "camera.sync":
        if conn.role != "dm":
            return
        await broadcast(
            room,
            {
                "type": "camera",
                "x": payload.get("x", 0),
                "y": payload.get("y", 0),
                "scale": payload.get("scale", 1),
            },
        )
        return

    # ---- undo / redo ------------------------------------------------------
    if op_type in ("undo", "redo"):
        await handle_undo_redo(conn, room, scene, op_type)
        return

    # ---- ops normales -----------------------------------------------------
    try:
        ops.check_payload_size(payload)
        if op_type == "batch":
            # Valida+aplica las sub-ops en orden (atómico) y devuelve la
            # inversa del batch, que fluye por el undo como una op más.
            inverse = ops.apply_batch(state, conn.role, conn.client_id, scene, payload)
        else:
            ops.validate(state, conn.role, conn.client_id, scene, op_type, payload)
            inverse = ops.compute_inverse(state, scene, op_type, payload)
            ops.apply(state, scene, conn.client_id, op_type, payload)
    except ops.OpError as exc:
        await send(conn, {"type": "error", "opId": op_id, "reason": str(exc)})
        return

    undo_manager.push_undo(conn.campaign_id, conn.client_id, inverse)

    prefix = op_type.split(".", 1)[0]
    if prefix == "scene":
        await state.flush()  # persistir cambio de escena/calibración de inmediato
        await broadcast_scene_state(conn, room, scene, op_type, payload)
        return

    # Normalización del broadcast
    bcast_type, bcast_payload = op_type, payload
    if op_type.endswith(".duplicate"):
        new_id = payload["newId"]
        obj = state.objects[new_id]
        bcast_type = op_type.replace(".duplicate", ".add")
        bcast_payload = {
            "id": new_id,
            "z_index": obj.z_index,
            "data": json.loads(obj.data_json),
        }
    elif op_type.endswith(".setVariant"):
        obj = state.objects[payload["id"]]
        bcast_payload = {
            "id": payload["id"],
            "variantId": payload["variantId"],
            "data": json.loads(obj.data_json),
        }

    await broadcast(
        room,
        {
            "type": "op",
            "op": {
                "type": bcast_type,
                "opId": op_id,
                "payload": bcast_payload,
                "author": conn.name,
                "clientId": conn.client_id,
                "seq": room.next_seq(),
            },
        },
    )


async def handle_dice_roll(
    conn: Connection, room: Room, payload: Any, op_id: Any
) -> None:
    # Dos jugadores pueden tirar a la vez: todos deben recibir el mismo orden
    # para programar las animaciones de la mesa de forma idéntica.
    async with room.dice_lock:
        await _handle_dice_roll(conn, room, payload, op_id)


async def _handle_dice_roll(
    conn: Connection, room: Room, payload: Any, op_id: Any
) -> None:
    try:
        if not isinstance(op_id, str) or not 1 <= len(op_id) <= 128:
            raise dice.DiceError("La tirada necesita un identificador válido.")
        # Reenviar el mismo pedido no genera una segunda tirada.
        previous = next((r for r in room.visible_rolls(conn)
                         if r["opId"] == op_id and r["clientId"] == conn.client_id), None)
        if previous is not None:
            await send(conn, {"type": "dice.result", "roll": dice.roll_for_client(previous, conn.client_id)})
            return
        if not isinstance(payload, dict):
            raise dice.DiceError("El pedido de tirada debe ser un objeto.")
        label = payload.get("label", "")
        if not isinstance(label, str) or len(label) > 80:
            raise dice.DiceError("La etiqueta puede tener hasta 80 caracteres.")
        visibility = payload.get("visibility", "public")
        if visibility not in ("public", "screen", "private"):
            raise dice.DiceError("Elegí una tirada pública, en pantalla o privada.")
        result = dice.roll_expression(payload.get("expression"))
    except dice.DiceError as exc:
        await send(conn, {"type": "dice.error", "opId": op_id, "reason": str(exc)})
        return
    roll = {
        **result,
        "id": uuid.uuid4().hex,
        "opId": op_id,
        "clientId": conn.client_id,
        "author": conn.name,
        "color": room.dice_color(conn.client_id),
        "label": label.strip(),
        "visibility": visibility,
        "createdAt": time.time(),
    }
    history = room.dice_rolls
    if visibility == "private":
        history = room.private_dice.setdefault(conn.dice_owner, deque(maxlen=dice.HISTORY_LIMIT))
    history.append(roll)
    dead: list[Connection] = []
    for recipient in room.conns:
        if visibility == "private" and recipient.dice_owner != conn.dice_owner:
            continue
        try:
            await send(recipient, {"type": "dice.result", "roll": dice.roll_for_client(roll, recipient.client_id)})
        except Exception:  # noqa: BLE001
            dead.append(recipient)
    for recipient in dead:
        if recipient in room.conns:
            room.conns.remove(recipient)


async def handle_undo_redo(
    conn: Connection, room: Room, scene: db.Scene, kind: str
) -> None:
    inverse = ops.undo_step(
        state, scene, undo_manager, conn.campaign_id, conn.client_id, kind
    )
    if inverse is None:
        return
    await broadcast(
        room,
        {
            "type": "op",
            "op": {
                "type": inverse["type"],
                "opId": None,
                "payload": inverse["payload"],
                "author": conn.name,
                "clientId": conn.client_id,
                "seq": room.next_seq(),
            },
        },
    )


async def broadcast_scene_state(
    conn: Connection,
    room: Room,
    scene: db.Scene,
    op_type: str,
    payload: dict[str, Any],
) -> None:
    if op_type == "scene.switch":
        # Todos siguen a la nueva escena activa: snapshot fresco para cada uno.
        for c in list(room.conns):
            try:
                await send(c, build_snapshot(c))
            except Exception:  # noqa: BLE001
                pass
        await broadcast(room, {"type": "scene.switched", "sceneId": payload["sceneId"]})
        return

    if not scene.is_active:
        return
    await broadcast(
        room,
        {
            "type": "scene.update",
            "scenes": [
                _scene_summary(s) for s in state.campaign_scenes(conn.campaign_id)
            ],
            "scene": _scene_details(scene),
        },
    )
