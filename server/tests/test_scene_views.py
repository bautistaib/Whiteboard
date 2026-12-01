"""Vistas individuales, reunión de mesa y entrega de mensajes por escena."""

from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient

from app import permissions, ws
from app.main import create_app
from app.state import state


@pytest.fixture
def client(campaign):
    ws.rooms.pop("camp1", None)
    with TestClient(create_app()) as client:
        yield client
    ws.rooms.pop("camp1", None)


@contextmanager
def tab(client, cookie, *, role="player", client_id=None, token=None):
    url = f"/ws/{token or role + 'token'}?clientId={client_id or cookie}"
    headers = {"cookie": f"{permissions.COOKIE_NAME}={cookie}"}
    with client.websocket_connect(url, headers=headers) as sock:
        yield sock


def messages(sock):
    # El eco delimita la cola y permite afirmar ausencias sin dormir ni esperar
    # indefinidamente a que llegue un mensaje que podría faltar.
    sock.send_json({"type": "heartbeat", "sentAt": 123})
    result = []
    while True:
        message = sock.receive_json()
        if message["type"] == "heartbeat" and message["sentAt"] == 123:
            return result
        result.append(message)


def only(events, kind):
    found = [event for event in events if event["type"] == kind]
    assert len(found) == 1, (kind, events)
    return found[0]


def send(sock, kind, payload=None, *, origin=None, op_id="request"):
    message = {"type": kind, "payload": payload or {}, "opId": op_id}
    if origin is not None:
        message["sceneId"] = origin
    sock.send_json(message)


def create_scene(dm, scene_id="cave"):
    send(dm, "scene.create", {"id": scene_id, "name": scene_id})
    assert any(s["id"] == scene_id for s in only(messages(dm), "scene.update")["scenes"])


def view(sock, target, origin):
    send(sock, "scene.view", {"sceneId": target}, origin=origin)
    snapshot = only(messages(sock), "scene.snapshot")
    assert snapshot["scene"]["id"] == snapshot["sceneId"] == target
    assert (snapshot["reason"], snapshot["opId"]) == ("view", "request")
    return snapshot


def test_personal_view_follows_browser_tabs_but_separates_roles_and_campaigns(client):
    with tab(client, "shared", role="dm") as dm:
        create_scene(dm)
        with tab(client, "shared", client_id="one") as first, tab(client, "shared", client_id="two") as other_tab:
            messages(first)
            messages(other_tab)
            messages(dm)
            snapshot = view(first, "cave", "scene1")
            assert "navigate" not in snapshot["permissions"]
            assert only(messages(other_tab), "scene.snapshot")["scene"]["id"] == "cave"
            assert not any(m["type"] == "scene.snapshot" for m in messages(dm))
            assert [s["id"] for s in snapshot["scenes"] if s["isActive"]] == ["scene1"]
        with tab(client, "shared", client_id="reconnected") as returning:
            assert only(messages(returning), "scene.snapshot")["scene"]["id"] == "cave"
        with tab(client, "other", client_id="one") as different_browser:
            assert only(messages(different_browser), "scene.snapshot")["scene"]["id"] == "scene1"

        urls = client.post("/api/campaigns", json={"name": "Otra campaña"}).json()
        with tab(client, "shared", token=urls["player_url"].split("/")[-1]) as elsewhere:
            foreign = only(messages(elsewhere), "scene.snapshot")["scene"]["id"]
            assert foreign not in ("scene1", "cave")
            send(elsewhere, "scene.view", {"sceneId": "cave"}, origin=foreign)
            assert only(messages(elsewhere), "error")["opId"] == "request"
            send(dm, "scene.view", {"sceneId": foreign}, origin="scene1")
            assert only(messages(dm), "error")["opId"] == "request"


def test_scene_traffic_and_undo_are_local_while_dice_remain_shared(client):
    with tab(client, "master", role="dm") as dm, tab(client, "base") as base, tab(client, "caver") as cave:
        create_scene(dm)
        messages(cave)
        messages(base)
        send(dm, "token.add", {"id": "base-token", "data": {}}, origin="scene1")
        only(messages(dm), "op")
        view(cave, "cave", "scene1")
        messages(base)
        view(dm, "cave", "scene1")
        send(dm, "token.add", {"id": "cave-token", "data": {}}, origin="cave")
        send(dm, "cursor.move", {"x": 10, "y": 20}, origin="cave")
        send(dm, "ping", {"x": 21, "y": 30}, origin="cave")
        send(dm, "camera.sync", {"x": 30, "y": 40, "scale": 2}, origin="cave")
        send(dm, "scene.setGrid", {"patch": {"cellSize": 97}}, origin="cave")
        send(dm, "dice.roll", {"expression": "d6"})
        messages(dm)
        local = messages(cave)
        remote = messages(base)
        for kind in ("op", "presence.cursor", "ping", "camera"):
            assert only(local, kind)["sceneId"] == "cave"
            assert not any(m["type"] == kind for m in remote)
        assert only(local, "scene.update")["scene"]["grid"]["cellSize"] == 97
        for event in remote:
            if event["type"] == "scene.update":
                assert event["scene"]["id"] == "scene1" and event["scene"]["grid"]["cellSize"] != 97
        assert only(local, "dice.result") == only(remote, "dice.result")
        # Las coordenadas privadas de la escena tampoco viajan dentro del roster.
        send(base, "presence.rename", {"name": "Base"})
        users = only(messages(base), "presence")["users"]
        assert next(u for u in users if u["clientId"] == "master")["cursor"] is None

        send(dm, "undo", origin="cave")
        assert only(messages(dm), "op")["op"]["payload"]["id"] == "cave-token"
        assert only(messages(cave), "op")["sceneId"] == "cave"
        assert not any(m["type"] == "op" for m in messages(base))
        assert "cave-token" not in state.objects and "base-token" in state.objects
        view(dm, "scene1", "cave")
        send(dm, "undo", origin="scene1")
        assert only(messages(dm), "op")["op"]["payload"]["id"] == "base-token"
        assert only(messages(base), "op")["sceneId"] == "scene1"
        assert not any(m["type"] == "op" for m in messages(cave))
        view(dm, "cave", "scene1")
        send(dm, "redo", origin="cave")
        assert only(messages(dm), "op")["op"]["payload"]["id"] == "cave-token"
        assert state.objects["cave-token"].scene_id == "cave"
        assert "base-token" not in state.objects


def test_stale_scene_envelopes_cannot_apply_or_relay_in_new_view(client):
    with tab(client, "master", role="dm") as dm, tab(client, "other") as player:
        create_scene(dm)
        messages(player)
        view(dm, "cave", "scene1")
        view(player, "cave", "scene1")
        send(dm, "token.add", {"id": "valid", "data": {}}, origin="cave")
        only(messages(dm), "op")
        messages(player)
        stale_ops = {
            "token.add": {"id": "stale", "data": {}},
            "cursor.move": {"x": 1, "y": 2},
            "camera.sync": {"x": 1, "y": 2, "scale": 2},
            "ping": {"x": 1, "y": 2},
            "undo": {},
            "scene.setGrid": {"patch": {"cellSize": 198}},
            "scene.view": {"sceneId": "scene1"},
        }
        for kind, payload in stale_ops.items():
            send(dm, kind, payload, origin="scene1", op_id=kind)
        errors = [e["opId"] for e in messages(dm) if e["type"] == "error"]
        assert errors == list(stale_ops)
        assert not any(m["type"] in {"op", "presence.cursor", "camera", "ping", "scene.update", "scene.snapshot"}
                       for m in messages(player))
        assert "stale" not in state.objects and state.objects["valid"].scene_id == "cave"
        send(dm, "token.add", {"id": "legacy", "data": {}})
        assert only(messages(dm), "op")["sceneId"] == "cave"
        assert state.objects["legacy"].scene_id == "cave"


def test_gather_requires_rights_and_brings_online_offline_and_new_players(client):
    with tab(client, "master", role="dm") as dm, tab(client, "leader") as leader:
        create_scene(dm)
        create_scene(dm, "forest")
        initial = only(messages(leader), "scene.snapshot")
        member = initial["you"]["memberId"]
        with tab(client, "away") as offline:
            assert only(messages(offline), "scene.snapshot")["scene"]["id"] == "scene1"
            view(offline, "forest", "scene1")
        view(leader, "cave", "scene1")
        for kind in ("scene.gather", "scene.switch"):
            send(leader, kind, {"sceneId": "cave"}, origin="cave")
            assert only(messages(leader), "error")["opId"] == "request"
        assert not any(m["type"] == "scene.snapshot" for m in messages(dm))
        send(dm, "permissions.set", {"memberId": member, "permission": "navigate", "enabled": True})
        only(messages(dm), "permissions.update")
        assert "navigate" in only(messages(leader), "permissions.update")["permissions"]
        send(leader, "scene.gather", {"sceneId": "scene1"}, origin="cave")
        assert only(messages(leader), "error")["opId"] == "request"
        send(leader, "scene.gather", {"sceneId": "cave"}, origin="cave")
        for sock in (leader, dm):
            snap = only(messages(sock), "scene.snapshot")
            assert snap["scene"]["id"] == "cave"
            assert snap["reason"] == "gather"
            assert snap.get("opId") == ("request" if sock is leader else None)
            assert [s["id"] for s in snap["scenes"] if s["isActive"]] == ["cave"]
        for cookie in ("away", "new"):
            with tab(client, cookie) as newcomer:
                assert only(messages(newcomer), "scene.snapshot")["scene"]["id"] == "cave"


def test_deleting_occupied_scene_moves_only_affected_views_to_default(client):
    with tab(client, "master", role="dm") as dm, tab(client, "watcher") as occupied:
        create_scene(dm)
        create_scene(dm, "forest")
        messages(occupied)
        view(occupied, "cave", "scene1")
        with tab(client, "away") as offline:
            messages(offline)
            view(offline, "cave", "scene1")
        view(dm, "forest", "scene1")
        send(dm, "scene.delete", {"sceneId": "cave"}, origin="forest")
        own = only(messages(dm), "scene.update")
        assert own["scene"]["id"] == "forest"
        assert sorted(s["id"] for s in own["scenes"]) == ["forest", "scene1"]
        assert only(messages(occupied), "scene.snapshot")["scene"]["id"] == "scene1"
        with tab(client, "away") as returning:
            assert only(messages(returning), "scene.snapshot")["scene"]["id"] == "scene1"
