"""Operaciones del whiteboard: validación, aplicación al estado e inversas.

Wire format (cliente→server): {"type": "token.move", "opId": "<uuid>", "payload": {...}}
Batch (cliente→server):     {"type": "batch", "opId": "<uuid>", "payload": {"ops": [...]}}
Broadcast (server→cliente):  {"type": "op", "op": {...campos + author, seq}}
(el batch se broadcastea como UNA op "batch" con las sub-ops originales)

Semántica de undo (spec): las inversas se aplican como ops nuevas broadcasteadas;
best-effort ante conflictos (objeto ausente → descartar; last-writer-wins).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from . import db
from .grid import GridConfig
from .state import AppState, Role, touch

# prefijo → tipo de objeto en la tabla objects
OBJECT_TYPES: dict[str, str] = {
    "token": "token",
    "draw": "path",
    "shape": "shape",
    "text": "text",
    "aoe": "aoe",
    "group": "group",
    "image": "image",
}

# Tamaño máximo del payload JSON de una op (single o batch): 256 KB.
# Se mide sobre el payload COMPLETO del mensaje entrante, no por sub-op.
MAX_PAYLOAD_BYTES = 256 * 1024

# Límite de sub-ops por batch (spec cliente: 1–16).
MAX_BATCH_OPS = 16
MAX_HP = 2**53 - 1  # entero representable con precisión también en el cliente JS

SCENE_PERMISSIONS = {
    "switch": "navigate", "gather": "navigate",
    "create": "scenes", "rename": "scenes", "delete": "scenes",
    "setGrid": "maps", "setBackground": "maps", "setLink": "maps", "removeLink": "maps",
}
EPHEMERAL_OPS = {"cursor.move", "ping", "camera.sync", "presence.rename", "presence.visibility"}
META_OPS = {"undo", "redo"}


class OpError(Exception):
    """Op rechazada: se responde al autor con {"type": "error", ...}."""


def split_op(op_type: str) -> tuple[str, str]:
    """'token.move' → ('token', 'move')."""
    if "." not in op_type:
        raise OpError(f"tipo de op inválido: {op_type}")
    return tuple(op_type.split(".", 1))  # type: ignore[return-value]


def check_payload_size(payload: Any) -> None:
    """Rechaza ops cuyo payload serializado supera MAX_PAYLOAD_BYTES."""
    if len(json.dumps(payload).encode("utf-8")) > MAX_PAYLOAD_BYTES:
        raise OpError("payload demasiado grande (máx 256 KB)")


# ---- validación de permisos ----------------------------------------------


BOARD_OWNER_PREFIX = "board-v1:"


def _owns(owner: str, actor: str, legacy_id: str | None) -> bool:
    return owner == actor or (owner == legacy_id and not owner.startswith(BOARD_OWNER_PREFIX))


def _may_edit(scene: db.Scene, obj_type: str, owner: str, actor: str, manage_objects: bool,
              legacy_id: str | None) -> bool:
    if manage_objects or _owns(owner, actor, legacy_id):
        return True
    return obj_type == "token" and GridConfig.from_dict(json.loads(scene.grid_config_json)).playersMoveAny


def _valid_hp(value: Any, minimum: int, maximum: int) -> bool:
    return type(value) is int and minimum <= value <= maximum


def _validate_health(health: Any) -> None:
    if not (
        isinstance(health, dict) and health.keys() == {"current", "max", "visible"}
        and type(health["visible"]) is bool
        and _valid_hp(health["max"], 1, MAX_HP)
        and _valid_hp(health["current"], 0, health["max"])
    ):
        raise OpError("La vida debe ser un entero entre 0 y la vida máxima.")


def validate(
    state: AppState,
    role: Role,
    client_id: str,
    scene: db.Scene,
    op_type: str,
    payload: dict[str, Any],
    can: Callable[[str], bool] | None = None,
    legacy_id: str | None = None,
) -> None:
    def allowed(permission: str) -> bool:
        return can(permission) if can is not None else role == "dm"

    if op_type in META_OPS or op_type in EPHEMERAL_OPS:
        if op_type == "camera.sync" and not allowed("camera"):
            raise OpError("necesitás permiso del DM para transmitir la cámara")
        return

    prefix, action = split_op(op_type)

    if prefix == "scene":
        permission = SCENE_PERMISSIONS.get(action)
        if permission is None:
            raise OpError(f"op de escena desconocida: {op_type}")
        if not allowed(permission):
            raise OpError("necesitás permiso del DM para esta acción de escena")
        if action == "create":
            scene_id = payload.get("id")
            if not isinstance(scene_id, str) or not scene_id:
                raise OpError("se necesita un identificador para la escena nueva")
            if scene_id in state.scenes:
                raise OpError("el identificador de escena ya está en uso")
        if action == "setGrid" and role != "dm":
            current = GridConfig.from_dict(json.loads(scene.grid_config_json)).playersMoveAny
            patch = "patch" in payload
            grid = payload.get("patch" if patch else "grid", {})
            if not isinstance(grid, dict):
                raise OpError("configuración de grilla inválida")
            if grid.get("playersMoveAny", current if patch else GridConfig().playersMoveAny) is not current:
                raise OpError("solo el DM puede cambiar los permisos sobre tokens")
        return

    if prefix not in OBJECT_TYPES:
        raise OpError(f"tipo de op desconocido: {op_type}")

    if action in ("add", "duplicate"):
        if "owner" in payload and payload["owner"] != client_id:
            raise OpError("el propietario de un objeto nuevo es quien lo crea")
        new_id = payload.get("newId" if action == "duplicate" else "id")
        if not isinstance(new_id, str) or not new_id:
            raise OpError("se necesita un identificador para el objeto nuevo")
        existing = state.objects.get(new_id)
        if existing and (existing.scene_id != scene.id or not _owns(existing.owner, client_id, legacy_id)
                         or existing.type != OBJECT_TYPES[prefix]):
            raise OpError("el identificador de objeto ya está en uso")
        if prefix == "token" and existing and json.loads(existing.data_json).get("health") is not None:
            raise OpError("el identificador de ese token ya está en uso")
        if action == "add":
            if prefix == "token":
                data = payload.get("data", {})
                if not isinstance(data, dict):
                    raise OpError("los datos del token deben ser un objeto")
                if "health" in data:
                    if role != "dm":
                        raise OpError("Solo el DM puede asignar una barra de vida.")
                    _validate_health(data["health"])
            return

    obj_id = payload.get("id")
    if not isinstance(obj_id, str) or not obj_id:
        raise OpError(f"{op_type} requiere id")
    obj = state.objects.get(obj_id)
    if obj is None or obj.scene_id != scene.id:
        raise OpError("objeto inexistente o de otra escena")
    if obj.type != OBJECT_TYPES[prefix]:
        raise OpError("tipo de objeto incorrecto")

    if op_type == "token.health":
        if role != "dm":
            raise OpError("Solo el DM puede configurar la barra de vida.")
        if "health" not in payload:
            raise OpError("Falta la configuración de la barra de vida.")
        if payload["health"] is not None:
            _validate_health(payload["health"])
        return
    if op_type == "token.hp":
        health = json.loads(obj.data_json).get("health")
        if not health:
            raise OpError("El token no tiene una barra de vida.")
        if role != "dm" and not health["visible"]:
            raise OpError("La barra de vida del token debe estar visible.")
        if ("current" in payload) == ("delta" in payload):
            raise OpError("Indicá la vida actual o una cantidad para ajustar.")
        if "delta" in payload:
            delta = payload["delta"]
            if not _valid_hp(delta, -MAX_HP, MAX_HP) or delta == 0:
                raise OpError("La cantidad para ajustar debe ser un entero distinto de cero.")
        elif not _valid_hp(payload["current"], 0, health["max"]):
            raise OpError("La vida debe ser un entero entre 0 y la vida máxima.")
        return
    if op_type == "token.update":
        patch = payload.get("patch", {})
        if not isinstance(patch, dict) or "health" in patch:
            raise OpError("La barra de vida se edita desde su configuración.")

    if action == "reorder":
        z = payload.get("z_index")
        if isinstance(z, bool) or not isinstance(z, int):
            raise OpError("reorder requiere z_index entero")

    if action in ("move", "update", "remove", "setVariant", "duplicate", "reorder"):
        if _may_edit(scene, obj.type, obj.owner, client_id, allowed("objects"), legacy_id):
            return
        raise OpError("solo podés modificar tus propios objetos")

    raise OpError(f"acción desconocida: {op_type}")


# ---- aplicación al estado -------------------------------------------------


def apply(
    state: AppState,
    scene: db.Scene,
    client_id: str,
    op_type: str,
    payload: dict[str, Any],
    *,
    role: Role = "dm",
) -> None:
    """Muta el estado en memoria y marca dirty. Asume op ya validada."""
    prefix, action = split_op(op_type)

    if prefix == "scene":
        _apply_scene(state, scene, action, payload)
        return

    obj_type = OBJECT_TYPES[prefix]

    if action == "add" or action == "duplicate":
        data = payload.get("data", {})
        if action == "duplicate":
            src = state.objects[payload["id"]]
            data = json.loads(src.data_json)
            if prefix == "token" and role != "dm":
                data.pop("health", None)
            data["x"] = payload.get("x", data.get("x", 0))
            data["y"] = payload.get("y", data.get("y", 0))
        new_id = payload.get("newId") if action == "duplicate" else payload.get("id")
        assert new_id
        obj = db.SceneObject(
            id=new_id,
            scene_id=scene.id,
            type=obj_type,
            z_index=int(payload.get("z_index", _next_z(state, scene.id))),
            owner=client_id,
            data_json=json.dumps(data),
        )
        touch(obj)
        state.objects[obj.id] = obj
        state.mark_dirty(obj)
        return

    obj = state.objects[payload["id"]]
    data = json.loads(obj.data_json)

    if action == "move":
        data["x"], data["y"] = payload["x"], payload["y"]
    elif action == "update":
        patch = payload.get("patch", {})
        data.update(patch)
    elif action == "health":
        if payload["health"] is None:
            data.pop("health", None)
        else:
            data["health"] = payload["health"]
    elif action == "hp":
        health = data["health"]
        if "delta" in payload:
            health["current"] = max(0, min(health["max"], health["current"] + payload["delta"]))
        else:
            health["current"] = payload["current"]
    elif action == "setVariant":
        data["active_variant_id"] = payload["variantId"]
        variant = state.variants.get(payload["variantId"])
        if variant is not None:
            data["asset_id"] = variant.asset_id
            data["size_cells"] = variant.size_cells
    elif action == "reorder":
        obj.z_index = int(payload["z_index"])
    elif action == "remove":
        del state.objects[obj.id]
        state.mark_deleted(obj)
        return
    else:
        raise OpError(f"acción desconocida: {op_type}")

    obj.data_json = json.dumps(data)
    touch(obj)
    state.mark_dirty(obj)


def _apply_scene(
    state: AppState, scene: db.Scene, action: str, payload: dict[str, Any]
) -> None:
    if action in ("setGrid", "setBackground", "setLink", "removeLink") and payload.get("sceneId", scene.id) != scene.id:
        raise OpError("la escena de origen ya no está activa")
    if action == "setGrid":
        # Compartimos la columna JSON, pero editar la grilla nunca reemplaza sus enlaces.
        config = json.loads(scene.grid_config_json)
        is_patch = "patch" in payload
        grid = payload.get("patch" if is_patch else "grid", {})
        if not isinstance(grid, dict):
            raise OpError("configuración de grilla inválida")
        next_grid = {**config, **grid} if is_patch else dict(grid)
        if is_patch and isinstance(grid.get("backgroundTransform"), dict):
            next_grid["backgroundTransform"] = {
                **(config.get("backgroundTransform") or {}), **grid["backgroundTransform"],
            }
        next_grid.pop("sceneLinks", None)
        if config.get("sceneLinks"):
            next_grid["sceneLinks"] = config["sceneLinks"]
        scene.grid_config_json = json.dumps(next_grid)
        state.mark_dirty(scene)
    elif action in ("setLink", "removeLink"):
        target_id = payload.get("targetId")
        target = state.scenes.get(target_id) if isinstance(target_id, str) else None
        if target is None or target.campaign_id != scene.campaign_id or target.id == scene.id:
            raise OpError("destino de marcador inválido")
        config = json.loads(scene.grid_config_json)
        links = config.setdefault("sceneLinks", {})
        if action == "setLink":
            x, y = payload.get("x"), payload.get("y")
            if not all(isinstance(v, (float, int)) and not isinstance(v, bool)
                       and -1e12 <= v <= 1e12 for v in (x, y)):
                raise OpError("posición de marcador inválida")
            links[target.id] = {"x": x, "y": y}
        else:
            links.pop(target.id, None)
        scene.grid_config_json = json.dumps(config)
        state.mark_dirty(scene)
    elif action == "setBackground":
        asset_id = payload.get("assetId")
        if asset_id is not None:
            asset = state.assets.get(asset_id) if isinstance(asset_id, str) else None
            if asset is None or asset.kind != "map" or asset.campaign_id != scene.campaign_id:
                raise OpError("elegí un mapa de esta campaña")
        scene.background_asset_id = asset_id
        state.mark_dirty(scene)
    elif action == "rename":
        target = scene_destination(state, scene, payload.get("sceneId", scene.id))
        target.name = payload["name"]
        state.mark_dirty(target)
    elif action == "create":
        campaign_id = scene.campaign_id
        new_scene = db.Scene(
            id=payload["id"],
            campaign_id=campaign_id,
            name=payload.get("name", "Nueva escena"),
            grid_config_json=json.dumps(GridConfig().to_dict()),
            is_active=False,
            sort_order=len(state.campaign_scenes(campaign_id)),
        )
        state.scenes[new_scene.id] = new_scene
        state.mark_dirty(new_scene)
    elif action in ("switch", "gather"):
        target = scene_destination(state, scene, payload.get("sceneId"))
        if action == "gather" and target.id != scene.id:
            raise OpError("solo podés reunir a todos en la escena que estás viendo")
        previous = state.active_scene(scene.campaign_id)
        if previous is not None and previous.id != target.id:
            previous.is_active = False
            state.mark_dirty(previous)
        target.is_active = True
        state.mark_dirty(target)
    elif action == "delete":
        target = scene_destination(state, scene, payload.get("sceneId"))
        if target.is_active:
            raise OpError("no se puede borrar la escena activa")
        if len(state.campaign_scenes(scene.campaign_id)) <= 1:
            raise OpError("no se puede borrar la última escena")
        for source in state.campaign_scenes(scene.campaign_id):
            config = json.loads(source.grid_config_json)
            links = config.get("sceneLinks", {})
            if target.id in links:
                del links[target.id]
                source.grid_config_json = json.dumps(config)
                state.mark_dirty(source)
        for obj in [o for o in state.objects.values() if o.scene_id == target.id]:
            state.mark_deleted(obj)
            del state.objects[obj.id]
        state.mark_deleted(target)
        del state.scenes[target.id]
    else:
        raise OpError(f"op de escena desconocida: {action}")


def scene_destination(state: AppState, origin: db.Scene, target_id: object) -> db.Scene:
    target = state.scenes.get(target_id) if isinstance(target_id, str) else None
    if target is None or target.campaign_id != origin.campaign_id:
        raise OpError("escena inexistente o de otra campaña")
    return target


def _next_z(state: AppState, scene_id: str) -> int:
    top = 0
    for o in state.objects.values():
        if o.scene_id == scene_id:
            top = max(top, o.z_index)
    return top + 1


# ---- inversas (para undo por usuario) --------------------------------------


def compute_inverse(
    state: AppState,
    scene: db.Scene,
    op_type: str,
    payload: dict[str, Any],
) -> dict[str, Any] | None:
    """Inversa de una op de objetos. None si no es deshacible (escena/efímera)."""
    prefix, action = split_op(op_type)
    if prefix not in OBJECT_TYPES:
        return None

    if action == "add":
        return {"type": f"{prefix}.remove", "payload": {"id": payload["id"]}}

    if action == "duplicate":
        return {"type": f"{prefix}.remove", "payload": {"id": payload["newId"]}}

    if action == "remove":
        obj = state.objects.get(payload["id"])
        if obj is None:
            return None
        return {
            "type": f"{prefix}.add",
            "payload": {
                "id": obj.id,
                "z_index": obj.z_index,
                # escena donde se borró: si el DM cambió de escena, la
                # recreación se descarta (no resucita en la escena activa)
                "scene_id": obj.scene_id,
                "owner": obj.owner,
                "data": json.loads(obj.data_json),
            },
        }

    obj = state.objects.get(payload["id"])
    if obj is None:
        return None
    data = json.loads(obj.data_json)

    if action == "move":
        return {
            "type": f"{prefix}.move",
            "payload": {"id": obj.id, "x": data.get("x", 0), "y": data.get("y", 0)},
        }
    if action == "health":
        return {
            "type": op_type,
            "payload": {"id": obj.id, "health": data.get("health")},
        }
    if action == "hp":
        health = data.get("health")
        return {"type": op_type, "payload": {"id": obj.id, "current": health["current"]}} if health else None
    if action in ("update", "setVariant", "restore"):
        # La vida se deshace por separado para preservar sus cambios y permisos.
        if prefix == "token":
            data.pop("health", None)
        return {
            "type": f"{prefix}.restore",
            "payload": {"id": obj.id, "data": data},
        }
    if action == "reorder":
        return {
            "type": f"{prefix}.reorder",
            "payload": {"id": obj.id, "z_index": obj.z_index},
        }
    return None


def apply_inverse(
    state: AppState,
    scene: db.Scene,
    client_id: str,
    inverse: dict[str, Any],
    manage_objects: bool = True,
    legacy_id: str | None = None,
    *,
    role: Role = "dm",
) -> bool:
    """Aplica una inversa. False si se descartó (objeto ausente, per spec)."""
    op_type = inverse["type"]
    payload = inverse["payload"]
    prefix, action = split_op(op_type)

    if action in ("health", "hp"):
        try:
            validate(state, role, client_id, scene, op_type, payload)
        except OpError:
            return False
        apply(state, scene, client_id, op_type, payload)
        return True

    if action in ("restore", "move", "remove", "reorder"):
        obj = state.objects.get(payload["id"])
        if (obj is None or obj.scene_id != scene.id or obj.type != OBJECT_TYPES[prefix]
                or not _may_edit(scene, obj.type, obj.owner, client_id, manage_objects, legacy_id)):
            return False
        if action == "restore":
            data = dict(payload["data"])
            if prefix == "token":
                current = json.loads(obj.data_json)
                if "health" in current:
                    data["health"] = current["health"]
            obj.data_json = json.dumps(data)
            touch(obj)
            state.mark_dirty(obj)
        else:
            apply(state, scene, client_id, op_type, payload)
        return True

    if action == "add":
        # recrear objeto borrado (idempotente por uuid del cliente).
        # Solo si seguimos en la escena donde se borró: las demás ramas
        # descartan cuando el objeto no es de la escena activa; acá no hay
        # objeto que chequear, así que manda el scene_id registrado.
        owner = payload.get("owner", client_id)
        if (payload.get("scene_id") != scene.id or payload["id"] in state.objects
                or not _may_edit(scene, OBJECT_TYPES[prefix], owner, client_id, manage_objects, legacy_id)):
            return False
        apply(state, scene, owner, op_type, payload)
        return True

    raise OpError(f"inversa desconocida: {op_type}")


# ---- batches -----------------------------------------------------------------


def apply_batch(
    state: AppState,
    role: Role,
    client_id: str,
    scene: db.Scene,
    payload: dict[str, Any],
    can: Callable[[str], bool] | None = None,
    legacy_id: str | None = None,
    *,
    wire_ops: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Valida y aplica un batch de sub-ops EN ORDEN. Devuelve la inversa (batch).

    Atómico: si alguna sub-op falla la validación, se revierte lo ya aplicado
    y se rechaza el batch entero (el llamador no apila undo ni broadcastea).
    """
    sub_ops = payload.get("ops")
    if not isinstance(sub_ops, list) or not 1 <= len(sub_ops) <= MAX_BATCH_OPS:
        raise OpError(f"batch requiere entre 1 y {MAX_BATCH_OPS} sub-ops")

    # Chequeo estructural previo (sin tocar estado): sub-ops bien formadas,
    # solo ops persistidas de objetos, sin batches anidados.
    for sub in sub_ops:
        if not isinstance(sub, dict) or not isinstance(sub.get("type"), str):
            raise OpError("sub-op de batch inválida")
        if not isinstance(sub.get("payload"), dict):
            raise OpError(f"sub-op sin payload: {sub.get('type')}")
        sub_type: str = sub["type"]
        if sub_type == "batch":
            raise OpError("no se permiten batches anidados")
        prefix, _action = split_op(sub_type)  # raise si no tiene '.'
        if prefix not in OBJECT_TYPES:
            raise OpError(f"op no admitida en batch: {sub_type}")

    # Interleave: validar → computar inversa → aplicar, con el estado
    # evolucionando entre sub-ops (remove-then-add del mismo id funciona).
    done: list[dict[str, Any]] = []  # inversas de lo ya aplicado (rollback)
    try:
        for sub in sub_ops:
            validate(state, role, client_id, scene, sub["type"], sub["payload"], can, legacy_id)
            inv = compute_inverse(state, scene, sub["type"], sub["payload"])
            apply(state, scene, client_id, sub["type"], sub["payload"], role=role)
            assert inv is not None  # op de objeto ya validada siempre tiene inversa
            done.append(inv)
            if wire_ops is not None:
                wire_ops.append(wire_operation(state, sub["type"], sub["payload"]))
    except OpError:
        for inv in reversed(done):
            apply_inverse(state, scene, client_id, inv)
        raise
    # La inversa del batch es un batch de las sub-inversas en orden inverso.
    return {"type": "batch", "payload": {"ops": list(reversed(done))}}


def apply_batch_inverse(
    state: AppState,
    scene: db.Scene,
    client_id: str,
    sub_inverses: list[dict[str, Any]],
    manage_objects: bool = True,
    legacy_id: str | None = None,
    *,
    role: Role = "dm",
) -> tuple[dict[str, Any] | None, bool]:
    """Aplica las sub-inversas de un batch en orden (camino de undo/redo).

    Computa cada re-inversa contra el estado evolucionado y devuelve la
    re-inversa del batch (sub-inversas en orden inverso). Si alguna se
    descarta (objeto ausente, per spec), se revierte lo aplicado y el batch
    entero se descarta: (None, False).
    """
    done: list[dict[str, Any]] = []  # re-inversas de lo ya aplicado (rollback)
    re_invs: list[dict[str, Any]] = []
    for inv in sub_inverses:
        re_inv = compute_inverse(state, scene, inv["type"], inv["payload"])
        if not apply_inverse(state, scene, client_id, inv, manage_objects, legacy_id, role=role):
            for r in reversed(done):
                apply_inverse(state, scene, client_id, r)
            return None, False
        if re_inv is not None:
            re_invs.append(re_inv)
            done.append(re_inv)
    return {"type": "batch", "payload": {"ops": list(reversed(re_invs))}}, True


def undo_step(
    state: AppState,
    scene: db.Scene,
    undo_mgr: Any,
    campaign_id: str,
    client_id: str,
    kind: str,  # "undo" | "redo"
    manage_objects: bool = True,
    legacy_id: str | None = None,
    scene_scope: str | None = None,
    *,
    role: Role = "dm",
) -> dict[str, Any] | None:
    """Un paso de undo/redo: devuelve la inversa aplicada (para broadcast).

    Si la inversa se descarta (objeto ausente), sigue con la anterior (spec).
    """
    import logging

    log = logging.getLogger("ops.undo")
    guard = 0
    while guard < 50:
        guard += 1
        if kind == "undo":
            inverse = undo_mgr.pop_undo(campaign_id, client_id, scene_scope)
        else:
            inverse = undo_mgr.pop_redo(campaign_id, client_id, scene_scope)
        if inverse is None:
            return None

        if inverse["type"] == "batch":
            # La re-inversa de un batch solo se puede computar contra el
            # estado evolucionando: apply_batch_inverse intercala ambas cosas.
            re_inverse, applied = apply_batch_inverse(
                state, scene, client_id, inverse["payload"]["ops"], manage_objects, legacy_id, role=role
            )
        else:
            re_inverse = compute_inverse(state, scene, inverse["type"], inverse["payload"])
            try:
                applied = apply_inverse(state, scene, client_id, inverse, manage_objects, legacy_id, role=role)
            except OpError:
                applied = False
        if not applied:
            log.info("inversa descartada (%s de %s): %s", kind, client_id, inverse)
            continue

        if re_inverse is not None:
            if kind == "undo":
                undo_mgr.push_redo(campaign_id, client_id, re_inverse, scene_scope)
            else:
                undo_mgr.push_undo_from_redo(campaign_id, client_id, re_inverse, scene_scope)
        return inverse
    return None


def wire_operation(state: AppState, op_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Normaliza ops cuyo resultado se resuelve en el servidor."""
    if op_type == "token.hp":
        obj = state.objects[payload["id"]]
        payload = {"id": obj.id, "current": json.loads(obj.data_json)["health"]["current"]}
    elif op_type.endswith(".duplicate"):
        obj = state.objects[payload["newId"]]
        op_type = op_type.replace(".duplicate", ".add")
        payload = {"id": obj.id, "z_index": obj.z_index, "data": json.loads(obj.data_json)}
    elif op_type.endswith(".setVariant"):
        obj = state.objects[payload["id"]]
        data = json.loads(obj.data_json)
        if obj.type == "token":
            data.pop("health", None)
        payload = {"id": obj.id, "variantId": payload["variantId"], "data": data}
    return {"type": op_type, "payload": payload}
