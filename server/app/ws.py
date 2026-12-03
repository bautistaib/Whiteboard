"""WebSocket: salas por campaña, snapshot al conectar, dispatch de ops."""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any

from fastapi import Response, WebSocket

from . import db, dice, ops, permissions
from .state import AppState, Role, state
from .undo import undo_manager

log = logging.getLogger("ws")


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
    browser_cookie: str | None = None
    scene_id: str = ""
    connection_id: str = field(default_factory=lambda: uuid.uuid4().hex)

    @property
    def dice_owner(self) -> tuple[str, str, str]:
        return self.client_id, self.role, self.browser_cookie or self.connection_id

    @property
    def member_id(self) -> str | None:
        return permissions.member_id(self.campaign_id, self.browser_cookie) if self.browser_cookie else None

    @cached_property
    def object_owner_id(self) -> str:
        scope = f"{self.campaign_id}:board:{self.role}"
        identity = permissions.member_id(scope, self.browser_cookie or self.connection_id)
        return f"{ops.BOARD_OWNER_PREFIX}{identity}"

    def can(self, permission: str) -> bool:
        return permissions.can(self.campaign_id, self.role, self.browser_cookie, permission)

    def remember_name(self) -> None:
        member = self.member_id
        if self.role == "player" and member:
            grant = permissions.records(self.campaign_id).get(member)
            if grant and grant["name"] != self.name:
                try:
                    permissions.set_grants(self.campaign_id, member, self.name, grant["permissions"])
                except OSError:
                    log.exception("No se pudo actualizar el nombre del participante")


class Room:
    def __init__(self) -> None:
        self.conns: list[Connection] = []
        self.views: dict[str, str] = {}
        self.board_lock = asyncio.Lock()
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


async def broadcast(
    room: Room, msg: dict[str, Any], *, scene_id: str | None = None,
    player_msg: dict[str, Any] | None = None,
) -> None:
    dead: list[Connection] = []
    text = json.dumps({**msg, "sceneId": scene_id} if scene_id is not None else msg)
    player_text = text
    if player_msg is not None:
        player_text = json.dumps({**player_msg, "sceneId": scene_id} if scene_id is not None else player_msg)
    for conn in list(room.conns):
        if scene_id is not None and conn.scene_id != scene_id:
            continue
        try:
            await conn.ws.send_text(text if conn.role == "dm" else player_text)
        except Exception:  # noqa: BLE001
            dead.append(conn)
    for conn in dead:
        if conn in room.conns:
            room.conns.remove(conn)


def presence_list(room: Room, scene_id: str) -> list[dict[str, Any]]:
    seen: dict[str, dict[str, Any]] = {}
    for c in room.conns:
        user = seen.setdefault(c.client_id, {
            "clientId": c.client_id,
            "name": c.name,
            "role": c.role,
            "sceneId": c.scene_id,
            "cursor": None,
            "visibleTabs": 0,
        })
        if c.scene_id == scene_id:
            user["sceneId"] = c.scene_id
            if c.cursor is not None:
                user["cursor"] = c.cursor
        user["visibleTabs"] += int(c.visible)
    return list(seen.values())


def permission_members(campaign_id: str, room: Room) -> dict[str, dict[str, Any]]:
    members = {
        key: {"id": key, **record, "online": False}
        for key, record in permissions.records(campaign_id).items()
    }
    for tab in room.conns:
        member = tab.member_id
        if tab.role == "player" and member:
            item = members.setdefault(member, {"id": member, "permissions": []})
            item.update(name=tab.name, online=True)
    return members


def permission_fields(conn: Connection, room: Room) -> dict[str, Any]:
    fields: dict[str, Any] = {
        "permissions": permissions.effective(conn.campaign_id, conn.role, conn.browser_cookie),
    }
    if conn.role == "dm":
        fields["permissionMembers"] = list(permission_members(conn.campaign_id, room).values())
    return fields


async def send_to_active(room: Room, conn: Connection, message: dict[str, Any]) -> None:
    try:
        await send(conn, message)
    except Exception:  # noqa: BLE001 — las otras pestañas siguen recibiendo el cambio
        if conn in room.conns:
            room.conns.remove(conn)


async def broadcast_presence(room: Room) -> None:
    for conn in list(room.conns):
        message: dict[str, Any] = {"type": "presence", "users": presence_list(room, conn.scene_id)}
        if conn.role == "dm":
            members = list(permission_members(conn.campaign_id, room).values())
            await send_to_active(room, conn, {**message, "permissionMembers": members})
        else:
            await send_to_active(room, conn, message)


def _object_json(obj: db.SceneObject, conn: Connection) -> dict[str, Any]:
    data = json.loads(obj.data_json)
    if obj.type == "token" and conn.role != "dm" and not (data.get("health") or {}).get("visible"):
        data.pop("health", None)
    return {
        "id": obj.id,
        "type": obj.type,
        "z": obj.z_index,
        "objectOwnerId": obj.owner,
        # Clientes anteriores comparan owner con su propio clientId al reconectar.
        "owner": conn.client_id if obj.owner == conn.object_owner_id else obj.owner,
        "data": data,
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
    scene = state.scenes.get(conn.scene_id)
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
        "sceneId": scene.id,
        "serverTime": time.time(),
        "you": {"clientId": conn.client_id, "name": conn.name, "role": conn.role,
                "memberId": conn.member_id, "objectOwnerId": conn.object_owner_id},
        **permission_fields(conn, get_room(conn.campaign_id)),
        "campaign": {"id": campaign.id, "name": campaign.name},
        "scene": _scene_details(scene),
        "scenes": [
            _scene_summary(s) for s in state.campaign_scenes(conn.campaign_id)
        ],
        "objects": [_object_json(o, conn) for o in state.scene_objects(scene.id)],
        "users": presence_list(get_room(conn.campaign_id), scene.id),
        "diceRolls": [dice.roll_for_client(roll, conn.client_id)
                      for roll in get_room(conn.campaign_id).visible_rolls(conn)],
        "library": {
            "assets": [a.public_info() for a in assets],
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
                "assets": [a.public_info() for a in assets],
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
            if conn.can("invite"):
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

    conn = Connection(ws=ws, campaign_id=campaign_id, client_id=client_id, name=name, role=role, visible=visible)
    conn.browser_cookie = ws.cookies.get(permissions.COOKIE_NAME)
    if conn.browser_cookie:
        await ws.accept()
    else:
        response = Response()
        conn.browser_cookie = permissions.ensure_cookie(ws, response)
        await ws.accept(headers=[(b"set-cookie", response.headers["set-cookie"].encode("latin-1"))])
    room = get_room(campaign_id)
    try:
        async with room.board_lock:
            default = state.active_scene(campaign_id)
            if default is None:
                await ws.close(code=4409)
                return
            conn.scene_id = room.views.get(conn.object_owner_id, default.id)
            room.conns.append(conn)
            conn.remember_name()
            await send(conn, build_snapshot(conn))
            if conn.can("invite"):
                await send(conn, {"type": "tunnel.url", "url": _player_url(conn)})
            await broadcast_presence(room)

        while True:
            raw = await ws.receive_text()
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if isinstance(msg, dict) and isinstance(msg.get("type"), str):
                await dispatch(conn, room, msg)
    except Exception:  # noqa: BLE001 — desconexión o error de red
        pass
    finally:
        if conn in room.conns:
            room.conns.remove(conn)
        try:
            await broadcast_presence(room)
        except Exception:  # noqa: BLE001
            pass


async def dispatch(
    conn: Connection, room: Room, msg: dict[str, Any]
) -> None:
    op_type = msg.get("type", "")
    payload = msg.get("payload") or {}
    op_id = msg.get("opId")

    if op_type == "permissions.set":
        await set_permission(conn, room, payload, op_id)
        return

    if op_type == "heartbeat":
        await send(conn, {"type": "heartbeat", "serverTime": time.time(), "sentAt": msg.get("sentAt")})
        return

    # ---- efímeras: no persisten ni entran al undo -----------------------
    if op_type == "dice.roll":
        await handle_dice_roll(conn, room, payload, op_id)
        return
    if op_type == "presence.visibility":
        visible = payload.get("visible") if isinstance(payload, dict) else None
        if isinstance(visible, bool) and conn.visible != visible:
            conn.visible = visible
            await broadcast_presence(room)
        return
    if op_type == "presence.rename":
        for tab in room.conns:
            if tab.object_owner_id == conn.object_owner_id and tab.client_id == conn.client_id:
                tab.name = str(payload.get("name", ""))[:32] or "Anónimo"
        conn.remember_name()
        await broadcast_presence(room)
        return

    async with room.board_lock:
        scene = state.scenes.get(conn.scene_id)
        try:
            if scene is None or ("sceneId" in msg and msg["sceneId"] != conn.scene_id):
                raise ops.OpError("Ya cambiaste de escena. Repetí la acción en la vista actual.")
            if not isinstance(payload, dict):
                raise ops.OpError("El contenido de la operación debe ser un objeto.")
            await dispatch_board(conn, room, scene, op_type, payload, op_id)
        except ops.OpError as exc:
            await send(conn, {"type": "error", "opId": op_id, "sceneId": conn.scene_id, "reason": str(exc)})


async def dispatch_board(conn: Connection, room: Room, scene: db.Scene, op_type: str,
                         payload: dict[str, Any], op_id: Any) -> None:
    if op_type == "scene.view":
        ops.check_payload_size(payload)
        target = ops.scene_destination(state, scene, payload.get("sceneId"))
        if target.is_active:
            room.views.pop(conn.object_owner_id, None)
        else:
            room.views[conn.object_owner_id] = target.id
        tabs = [tab for tab in room.conns if tab.object_owner_id == conn.object_owner_id]
        await change_views(room, tabs, target.id, "view", conn, op_id)
        await broadcast_presence(room)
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
            scene_id=scene.id,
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
            scene_id=scene.id,
        )
        return
    if op_type == "camera.sync":
        if not conn.can("camera"):
            raise ops.OpError("Necesitás permiso del DM para transmitir la cámara.")
        await broadcast(
            room,
            {
                "type": "camera",
                "x": payload.get("x", 0),
                "y": payload.get("y", 0),
                "scale": payload.get("scale", 1),
            },
            scene_id=scene.id,
        )
        return

    # ---- undo / redo ------------------------------------------------------
    if op_type in ("undo", "redo"):
        await handle_undo_redo(conn, room, scene, op_type)
        return

    # ---- ops normales -----------------------------------------------------
    ops.check_payload_size(payload)
    if op_type == "batch":
        wire_ops: list[dict[str, Any]] = []
        inverse = ops.apply_batch(
            state, conn.role, conn.object_owner_id, scene, payload, conn.can, conn.client_id, wire_ops=wire_ops,
        )
        operation = {"type": "batch", "payload": {"ops": wire_ops}}
    else:
        ops.validate(state, conn.role, conn.object_owner_id, scene, op_type, payload, conn.can, conn.client_id)
        inverse = ops.compute_inverse(state, scene, op_type, payload)
        ops.apply(state, scene, conn.object_owner_id, op_type, payload, role=conn.role)
        operation = ops.wire_operation(state, op_type, payload)
    undo_manager.push_undo(conn.campaign_id, conn.object_owner_id, inverse, scene.id)

    prefix = op_type.split(".", 1)[0]
    if prefix == "scene":
        await broadcast_scene_state(room, scene, op_type, payload, conn, op_id)
        return

    await broadcast_operation(conn, room, scene, operation, op_id)


def _player_operation(operation: dict[str, Any]) -> dict[str, Any]:
    op_type, payload = operation["type"], operation["payload"]
    if op_type == "batch":
        return {"type": "batch", "payload": {"ops": [_player_operation(sub) for sub in payload["ops"]]}}
    if op_type not in ("token.health", "token.hp", "token.add"):
        return operation
    health = payload.get("data", {}).get("health") if op_type == "token.add" else payload.get("health")
    if op_type == "token.add" and health is None:
        return operation
    # En un batch, el estado final también debe ser público para difundir sus valores intermedios.
    obj = state.objects.get(payload["id"])
    final = (json.loads(obj.data_json).get("health") or {}) if obj and obj.type == "token" else {}
    if final.get("visible"):
        if op_type == "token.hp":
            # Un ajuste del DM puede haberse aplicado mientras la barra estaba oculta.
            return {"type": op_type, "payload": {"id": payload["id"], "current": final["current"]}}
        if health and health["visible"]:
            return operation
    if op_type == "token.add":
        data = dict(payload["data"])
        data.pop("health", None)
        return {"type": op_type, "payload": {**payload, "data": data}}
    return {"type": "token.health", "payload": {"id": payload["id"], "health": None}}


async def broadcast_operation(
    conn: Connection, room: Room, scene: db.Scene, operation: dict[str, Any], op_id: Any,
) -> None:
    metadata = {
        "opId": op_id, "author": conn.name, "clientId": conn.client_id,
        "objectOwnerId": conn.object_owner_id, "seq": room.next_seq(),
    }
    await broadcast(
        room,
        {"type": "op", "op": {**operation, **metadata}},
        scene_id=scene.id,
        player_msg={"type": "op", "op": {**_player_operation(operation), **metadata}},
    )


async def set_permission(conn: Connection, room: Room, payload: Any, op_id: Any) -> None:
    try:
        if conn.role != "dm":
            raise ops.OpError("Solo el DM puede delegar permisos.")
        ops.check_payload_size(payload)
        if not isinstance(payload, dict):
            raise ops.OpError("El cambio de permiso debe ser un objeto.")
        member, key, enabled = payload.get("memberId"), payload.get("permission"), payload.get("enabled")
        if not isinstance(member, str) or key not in permissions.KEYS or not isinstance(enabled, bool):
            raise ops.OpError("Elegí un participante y un permiso válido.")
        target = permission_members(conn.campaign_id, room).get(member)
        if target is None:
            raise ops.OpError("El participante ya no está disponible.")
        keys = set(target["permissions"])
        if enabled:
            keys.add(key)
        else:
            keys.discard(key)
        permissions.set_grants(conn.campaign_id, member, target["name"], list(keys))
    except (ops.OpError, OSError) as exc:
        reason = str(exc) if isinstance(exc, ops.OpError) else "No se pudo guardar el cambio de permiso."
        await send(conn, {"type": "error", "opId": op_id, "reason": reason})
        return
    for tab in list(room.conns):
        if tab.role != "dm" and tab.member_id != member:
            continue
        message = {"type": "permissions.update", **permission_fields(tab, room)}
        if tab is conn:
            message["opId"] = op_id
        await send_to_active(room, tab, message)
        if key == "invite" and tab.role == "player":
            await send_to_active(room, tab, {"type": "tunnel.url", "url": _player_url(tab) if tab.can("invite") else None})
        if tab.role == "player" and not enabled and key in ("maps", "objects"):
            # Reconciliar previsualizaciones locales de grilla o arrastres en curso.
            async with room.board_lock:
                if tab in room.conns:
                    await send_to_active(room, tab, build_snapshot(tab))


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
        state, scene, undo_manager, conn.campaign_id, conn.object_owner_id, kind,
        conn.can("objects"), conn.client_id, scene.id, role=conn.role,
    )
    if inverse is None:
        return
    await broadcast_operation(conn, room, scene, inverse, None)


async def change_views(room: Room, tabs: list[Connection], scene_id: str, reason: str,
                       sender: Connection, op_id: Any) -> None:
    for tab in tabs:
        tab.scene_id = scene_id
        tab.cursor = None
    if reason != "view":
        await state.flush()
    for tab in tabs:
        snapshot = build_snapshot(tab)
        snapshot["reason"] = reason
        if tab is sender:
            snapshot["opId"] = op_id
        await send_to_active(room, tab, snapshot)


async def broadcast_scene_state(room: Room, scene: db.Scene, op_type: str, payload: dict[str, Any],
                                sender: Connection, op_id: Any) -> None:
    if op_type in ("scene.switch", "scene.gather"):
        room.views.clear()
        await change_views(room, list(room.conns), payload["sceneId"], "gather", sender, op_id)
        if op_type == "scene.switch":
            await broadcast(room, {"type": "scene.switched", "sceneId": payload["sceneId"]})
        await broadcast_presence(room)
        return

    if op_type == "scene.delete":
        deleted = payload["sceneId"]
        default = state.active_scene(scene.campaign_id)
        assert default is not None  # _apply_scene protege la escena predeterminada.
        affected = [c for c in room.conns if c.scene_id == deleted]
        room.views = {owner: view for owner, view in room.views.items() if view != deleted}
        undo_manager.clear_scene(scene.campaign_id, deleted)
        await change_views(room, affected, default.id, "delete", sender, op_id)
    else:
        affected = []
        await state.flush()

    if op_type in ("scene.create", "scene.rename", "scene.delete"):
        for tab in list(room.conns):
            if tab not in affected:
                await send_to_active(room, tab, scene_update(state.scenes[tab.scene_id]))
        if affected:
            await broadcast_presence(room)
    else:
        await broadcast_scene_update(room, scene)


def scene_update(scene: db.Scene) -> dict[str, Any]:
    return {
        "type": "scene.update",
        "sceneId": scene.id,
        "scene": _scene_details(scene),
        "scenes": [_scene_summary(s) for s in state.campaign_scenes(scene.campaign_id)],
    }


async def broadcast_scene_update(room: Room, scene: db.Scene) -> None:
    await broadcast(room, scene_update(scene), scene_id=scene.id)
