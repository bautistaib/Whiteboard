"""Tests de aplicación de ops, permisos e inversas (undo por usuario)."""

import json

import pytest

from app import ops
from app.state import state
from app.undo import UndoManager

DM = ("dm", "dm-client")
PLAYER = ("player", "player-client")


@pytest.mark.parametrize("kind", ["undo", "redo"])
def test_personal_history_cap_is_shared_across_scenes(kind):
    manager = UndoManager()
    push = manager.push_undo if kind == "undo" else manager.push_redo
    pop = manager.pop_undo if kind == "undo" else manager.pop_redo
    scenes = ("cueva", "bosque", "torre")
    sentinel = {"type": "token.remove", "payload": {"id": "original"}}
    push("campaign", "other-player", sentinel, scenes[0])
    push("other-campaign", "player", sentinel, scenes[0])
    for i in range(77):
        push("campaign", "player", {"type": "token.remove", "payload": {"id": str(i)}}, scenes[i % 3])
    for scene in scenes:
        actual = []
        while entry := pop("campaign", "player", scene):
            actual.append(entry["payload"]["id"])
        assert actual == [str(i) for i in reversed(range(27, 77)) if scenes[i % 3] == scene]
    assert pop("campaign", "other-player", scenes[0]) == sentinel
    assert pop("other-campaign", "player", scenes[0]) == sentinel


def add_token(scene, client_id="dm-client", obj_id="tok1", x=0, y=0):
    ops.apply(
        state,
        scene,
        client_id,
        "token.add",
        {"id": obj_id, "data": {"x": x, "y": y, "asset_id": "a1", "size_cells": 1}},
    )
    return state.objects[obj_id]


# ---- aplicación básica ----------------------------------------------------


def test_token_add_and_move(campaign):
    scene = campaign["scene"]
    add_token(scene)
    ops.apply(state, scene, "dm-client", "token.move", {"id": "tok1", "x": 5, "y": 7})
    data = json.loads(state.objects["tok1"].data_json)
    assert (data["x"], data["y"]) == (5, 7)


def test_add_is_idempotent_by_client_uuid(campaign):
    scene = campaign["scene"]
    payload = {"id": "tok1", "data": {"x": 1, "y": 1}}
    ops.apply(state, scene, "dm-client", "token.add", payload)
    ops.apply(state, scene, "dm-client", "token.add", payload)  # retry de reconexión
    assert len([o for o in state.objects.values() if o.id == "tok1"]) == 1


def test_update_merges_patch(campaign):
    scene = campaign["scene"]
    add_token(scene)
    ops.apply(
        state, scene, "dm-client", "token.update",
        {"id": "tok1", "patch": {"name": "Goblin", "rotation": 90}},
    )
    data = json.loads(state.objects["tok1"].data_json)
    assert data["name"] == "Goblin"
    assert data["rotation"] == 90
    assert data["x"] == 0  # no pisa lo que no viene en el patch


def test_remove(campaign):
    scene = campaign["scene"]
    add_token(scene)
    ops.apply(state, scene, "dm-client", "token.remove", {"id": "tok1"})
    assert "tok1" not in state.objects


# ---- permisos ---------------------------------------------------------------


def test_player_cannot_touch_scene(campaign):
    scene = campaign["scene"]
    with pytest.raises(ops.OpError):
        ops.validate(state, "player", "player-client", scene, "scene.switch", {"sceneId": "x"})
    with pytest.raises(ops.OpError):
        ops.validate(state, "player", "player-client", scene, "scene.setGrid", {"grid": {}})


def test_player_moves_own_token_but_not_others(campaign):
    scene = campaign["scene"]
    grid = json.loads(scene.grid_config_json)
    grid["playersMoveAny"] = False  # default es True; acá probamos el modo restrictivo
    scene.grid_config_json = json.dumps(grid)
    add_token(scene, client_id="player-client", obj_id="mine")
    add_token(scene, client_id="other-client", obj_id="theirs")
    ops.validate(state, "player", "player-client", scene, "token.move",
                 {"id": "mine", "x": 1, "y": 1})
    with pytest.raises(ops.OpError):
        ops.validate(state, "player", "player-client", scene, "token.move",
                     {"id": "theirs", "x": 1, "y": 1})


def test_player_moves_any_token_when_scene_allows(campaign):
    scene = campaign["scene"]
    grid = json.loads(scene.grid_config_json)
    grid["playersMoveAny"] = True
    scene.grid_config_json = json.dumps(grid)
    add_token(scene, client_id="other-client", obj_id="theirs")
    ops.validate(state, "player", "player-client", scene, "token.move",
                 {"id": "theirs", "x": 1, "y": 1})


def test_player_deletes_own_drawing_only(campaign):
    scene = campaign["scene"]
    ops.apply(state, scene, "player-client", "draw.add",
              {"id": "d1", "data": {"points": [0, 0, 10, 10], "color": "#f00"}})
    ops.apply(state, scene, "other-client", "draw.add",
              {"id": "d2", "data": {"points": [0, 0, 5, 5], "color": "#0f0"}})
    ops.validate(state, "player", "player-client", scene, "draw.remove", {"id": "d1"})
    with pytest.raises(ops.OpError):
        ops.validate(state, "player", "player-client", scene, "draw.remove", {"id": "d2"})
    # el DM borra cualquiera
    ops.validate(state, "dm", "dm-client", scene, "draw.remove", {"id": "d2"})


def test_player_only_dm_camera_sync(campaign):
    scene = campaign["scene"]
    with pytest.raises(ops.OpError):
        ops.validate(state, "player", "player-client", scene, "camera.sync", {})
    ops.validate(state, "dm", "dm-client", scene, "camera.sync", {})


@pytest.mark.parametrize(("op_type", "key"), [
    ("scene.create", "scenes"), ("scene.rename", "scenes"), ("scene.delete", "scenes"),
    ("scene.switch", "navigate"), ("scene.setGrid", "maps"), ("scene.setBackground", "maps"),
    ("scene.setLink", "maps"), ("scene.removeLink", "maps"), ("camera.sync", "camera"),
])
def test_each_board_permission_only_allows_its_operations(campaign, op_type, key):
    from app import permissions

    scene = campaign["scene"]
    payload = {"id": "esc2"} if op_type == "scene.create" else {}
    for granted in permissions.KEYS:
        if granted == key:
            ops.validate(state, "player", "ana", scene, op_type, payload, {granted}.__contains__)
        else:
            with pytest.raises(ops.OpError):
                ops.validate(state, "player", "ana", scene, op_type, payload, {granted}.__contains__)


def test_map_editor_cannot_change_token_permissions(campaign):
    scene = campaign["scene"]
    scene.grid_config_json = json.dumps({"playersMoveAny": False})
    for field in ("grid", "patch"):
        with pytest.raises(ops.OpError):
            ops.validate(state, "player", "ana", scene, "scene.setGrid",
                         {field: {"playersMoveAny": True}}, {"maps"}.__contains__)
    with pytest.raises(ops.OpError):
        ops.validate(state, "player", "ana", scene, "scene.setGrid",
                     {"grid": {"cellSize": 72}}, {"maps"}.__contains__)
    ops.validate(state, "player", "ana", scene, "scene.setGrid",
                 {"patch": {"cellSize": 72}}, {"maps"}.__contains__)


def test_object_permissions_on_batch_undo_and_redo(campaign):
    import asyncio

    from app import db
    from app.undo import undo_manager

    scene = campaign["scene"]
    ops.apply(state, scene, "dm", "draw.add", {"id": "wall", "data": {"x": 4}})
    # Se borra primero el dibujo ajeno; deshacer debe recrearlo con el dueño original.
    edits = {"ops": [
        {"type": "draw.remove", "payload": {"id": "wall"}},
        {"type": "draw.add", "payload": {"id": "mark"}},
    ]}
    grants = {"objects"}
    inv = ops.apply_batch(state, "player", "ana", scene, edits, grants.__contains__)
    undo_manager.push_undo("camp1", "ana", inv)
    assert ops.undo_step(state, scene, undo_manager, "camp1", "ana", "undo", manage_objects=True)
    assert state.objects["wall"].owner == "dm" and "mark" not in state.objects
    asyncio.run(state.flush())
    assert [(obj.id, obj.owner) for obj in db.load_all().objects] == [("wall", "dm")]

    grants.clear()
    assert not ops.undo_step(state, scene, undo_manager, "camp1", "ana", "redo", manage_objects=False)
    assert state.objects["wall"].owner == "dm" and "mark" not in state.objects
    with pytest.raises(ops.OpError):
        ops.apply_batch(state, "player", "ana", scene, edits, grants.__contains__)
    # Un undo que empezó revocando una alta propia también revierte ese paso si
    # el siguiente objeto del mismo lote requiere un permiso que ya se retiró.
    inv = ops.apply_batch(state, "player", "ana", scene, edits, {"objects"}.__contains__)
    undo_manager.push_undo("camp1", "ana", inv)
    assert not ops.undo_step(state, scene, undo_manager, "camp1", "ana", "undo", manage_objects=False)
    assert state.objects["mark"].owner == "ana" and "wall" not in state.objects


def test_op_on_other_scene_rejected(campaign):
    scene = campaign["scene"]
    ops.apply(state, scene, "dm-client", "token.add",
              {"id": "t-other", "data": {"x": 0, "y": 0}})
    # forzar objeto en otra escena
    state.objects["t-other"].scene_id = "otra-escena"
    with pytest.raises(ops.OpError):
        ops.validate(state, "dm", "dm-client", scene, "token.move",
                     {"id": "t-other", "x": 1, "y": 1})


# ---- inversas ----------------------------------------------------------------


def test_inverse_of_add_is_remove(campaign):
    scene = campaign["scene"]
    payload = {"id": "tok1", "data": {"x": 0, "y": 0}}
    inv = ops.compute_inverse(state, scene, "token.add", payload)
    assert inv == {"type": "token.remove", "payload": {"id": "tok1"}}


def test_inverse_of_remove_recreates_with_snapshot(campaign):
    scene = campaign["scene"]
    add_token(scene, x=3, y=4)
    inv = ops.compute_inverse(state, scene, "token.remove", {"id": "tok1"})
    assert inv is not None
    assert inv["type"] == "token.add"
    assert inv["payload"]["id"] == "tok1"
    assert inv["payload"]["data"]["x"] == 3


def test_inverse_of_move_is_move_back(campaign):
    scene = campaign["scene"]
    add_token(scene, x=3, y=4)
    inv = ops.compute_inverse(state, scene, "token.move", {"id": "tok1", "x": 9, "y": 9})
    assert inv == {"type": "token.move", "payload": {"id": "tok1", "x": 3, "y": 4}}


def test_inverse_of_update_is_full_restore(campaign):
    scene = campaign["scene"]
    add_token(scene)
    before = json.loads(state.objects["tok1"].data_json)
    inv = ops.compute_inverse(
        state, scene, "token.update", {"id": "tok1", "patch": {"name": "X"}}
    )
    assert inv is not None
    assert inv["type"] == "token.restore"
    assert inv["payload"]["data"] == before


def test_apply_inverse_discards_missing_object(campaign):
    scene = campaign["scene"]
    ok = ops.apply_inverse(
        state, scene, "dm-client",
        {"type": "token.move", "payload": {"id": "ghost", "x": 1, "y": 1}},
    )
    assert ok is False


# ---- reorder -----------------------------------------------------------------


def test_reorder_sets_z_and_orders_scene_objects(campaign):
    scene = campaign["scene"]
    add_token(scene, obj_id="tok1")
    add_token(scene, obj_id="tok2")
    add_token(scene, obj_id="tok3")
    assert [o.id for o in state.scene_objects(scene.id)] == ["tok1", "tok2", "tok3"]
    ops.apply(state, scene, "dm-client", "token.reorder", {"id": "tok1", "z_index": 99})
    assert state.objects["tok1"].z_index == 99
    assert [o.id for o in state.scene_objects(scene.id)] == ["tok2", "tok3", "tok1"]


def test_reorder_validate_requires_int_z_index(campaign):
    scene = campaign["scene"]
    add_token(scene)
    with pytest.raises(ops.OpError):
        ops.validate(state, "dm", "dm-client", scene, "token.reorder", {"id": "tok1"})
    with pytest.raises(ops.OpError):
        ops.validate(state, "dm", "dm-client", scene, "token.reorder",
                     {"id": "tok1", "z_index": "arriba"})
    with pytest.raises(ops.OpError):
        ops.validate(state, "dm", "dm-client", scene, "token.reorder",
                     {"id": "tok1", "z_index": True})
    ops.validate(state, "dm", "dm-client", scene, "token.reorder",
                 {"id": "tok1", "z_index": 7})


def test_reorder_permissions_like_move(campaign):
    scene = campaign["scene"]
    grid = json.loads(scene.grid_config_json)
    grid["playersMoveAny"] = False
    scene.grid_config_json = json.dumps(grid)
    add_token(scene, client_id="player-client", obj_id="mine")
    add_token(scene, client_id="other-client", obj_id="theirs")
    ops.validate(state, "player", "player-client", scene, "token.reorder",
                 {"id": "mine", "z_index": 5})
    with pytest.raises(ops.OpError):
        ops.validate(state, "player", "player-client", scene, "token.reorder",
                     {"id": "theirs", "z_index": 5})


def test_reorder_undo_roundtrip(campaign):
    scene = campaign["scene"]
    add_token(scene, obj_id="tok1")
    add_token(scene, obj_id="tok2")
    old_z = state.objects["tok1"].z_index
    inverse = ops.compute_inverse(state, scene, "token.reorder",
                                  {"id": "tok1", "z_index": 99})
    ops.apply(state, scene, "dm-client", "token.reorder", {"id": "tok1", "z_index": 99})
    from app.undo import undo_manager as um
    um.push_undo("camp1", "dm-client", inverse)
    assert state.objects["tok1"].z_index == 99
    inv = ops.undo_step(state, scene, um, "camp1", "dm-client", "undo")
    assert inv == {"type": "token.reorder", "payload": {"id": "tok1", "z_index": old_z}}
    assert state.objects["tok1"].z_index == old_z
    assert [o.id for o in state.scene_objects(scene.id)] == ["tok1", "tok2"]


# ---- group (dibujos compuestos) ----------------------------------------------


def test_group_add_update_remove_and_undo(campaign):
    scene = campaign["scene"]
    parts = [
        {"type": "path", "data": {"x": -10, "y": 0, "points": [0, 0, 20, 20]}},
        {"type": "text", "data": {"x": 5, "y": 5, "text": "hola"}},
    ]
    ops.apply(state, scene, "dm-client", "group.add",
              {"id": "g1", "data": {"x": 50, "y": 50, "rotation": 0, "parts": parts}})
    obj = state.objects["g1"]
    assert obj.type == "group"
    assert json.loads(obj.data_json)["parts"] == parts

    ops.apply(state, scene, "dm-client", "group.update",
              {"id": "g1", "patch": {"x": 99, "rotation": 90}})
    data = json.loads(state.objects["g1"].data_json)
    assert data["x"] == 99
    assert data["rotation"] == 90

    # la inversa del add es remove (undo genérico por prefijo)
    inv = ops.compute_inverse(state, scene, "group.add", {"id": "g1", "data": {}})
    assert inv == {"type": "group.remove", "payload": {"id": "g1"}}

    ops.apply(state, scene, "dm-client", "group.remove", {"id": "g1"})
    assert "g1" not in state.objects
