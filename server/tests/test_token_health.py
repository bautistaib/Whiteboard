import json

from fastapi.testclient import TestClient

from app import db
from app.main import create_app
from app.state import state


def send(sock, kind, **payload):
    sock.send_json({"type": kind, "opId": kind, "payload": payload})


def receive(sock, kind):
    for _ in range(20):
        message = sock.receive_json()
        if message["type"] == kind:
            return message
        assert message["type"] not in ("op", "error"), message
    raise AssertionError(f"No llegó {kind}")


def test_health_visibility_permissions_and_undo(campaign):
    with TestClient(create_app()) as client, client.websocket_connect("/ws/dmtoken") as dm:
        receive(dm, "scene.snapshot")
        send(dm, "scene.setGrid", patch={"playersMoveAny": False})
        receive(dm, "scene.update")
        send(dm, "token.add", id="orc", data={"x": 0, "y": 0})
        assert "health" not in receive(dm, "op")["op"]["payload"]["data"]

        with client.websocket_connect("/ws/playertoken") as player:
            receive(player, "scene.snapshot")
            hidden = {"current": 13, "max": 20, "visible": False}
            send(dm, "token.health", id="orc", health=hidden)
            assert receive(dm, "op")["op"]["payload"]["health"] == hidden
            assert receive(player, "op")["op"]["payload"]["health"] is None
            send(player, "token.hp", id="orc", current=2)
            assert receive(player, "error")["opId"] == "token.hp"

            visible = {**hidden, "visible": True}
            send(dm, "token.health", id="orc", health=visible)
            assert receive(dm, "op")["op"]["payload"]["health"] == visible
            assert receive(player, "op")["op"]["payload"]["health"] == visible
            send(player, "token.move", id="orc", x=64, y=64)
            assert receive(player, "error")["opId"] == "token.move"
            send(player, "token.health", id="orc", health={**visible, "max": 99})
            assert receive(player, "error")["opId"] == "token.health"
            send(player, "token.update", id="orc", patch={"health": visible})
            assert receive(player, "error")["opId"] == "token.update"
            send(player, "token.add", id="clone", data={"health": visible})
            assert receive(player, "error")["opId"] == "token.add"

            for invalid in (True, -1, 21, 1.5):
                send(player, "token.hp", id="orc", current=invalid)
                assert receive(player, "error")["opId"] == "token.hp"

            for action, payload, expected in [("token.hp", {"id": "orc", "current": 0}, 0),
                                               ("undo", {}, 13), ("redo", {}, 0)]:
                send(player, action, **payload)
                assert receive(dm, "op")["op"]["payload"]["current"] == expected
                assert receive(player, "op")["op"]["payload"]["current"] == expected

            send(dm, "token.health", id="orc", health=hidden)
            receive(dm, "op")
            assert receive(player, "op")["op"]["payload"]["health"] is None
            send(player, "undo")
            send(player, "heartbeat")
            receive(player, "heartbeat")
            assert json.loads(state.objects["orc"].data_json)["health"] == hidden

            send(dm, "token.health", id="orc", health=None)
            assert receive(dm, "op")["op"]["payload"]["health"] is None
            assert receive(player, "op")["op"]["payload"]["health"] is None
            send(dm, "undo")
            assert receive(dm, "op")["op"]["payload"]["health"] == hidden
            assert receive(player, "op")["op"]["payload"]["health"] is None

        with client.websocket_connect("/ws/playertoken") as returning:
            objects = receive(returning, "scene.snapshot")["objects"]
            assert "health" not in objects[0]["data"]
        with client.websocket_connect("/ws/dmtoken") as returning:
            objects = receive(returning, "scene.snapshot")["objects"]
            assert objects[0]["data"]["health"] == hidden

    saved = next(obj for obj in db.load_all().objects if obj.id == "orc")
    assert json.loads(saved.data_json)["health"] == hidden


def test_health_stays_private_in_batch_copies_and_object_undo(campaign):
    with TestClient(create_app()) as client, client.websocket_connect("/ws/dmtoken") as dm:
        receive(dm, "scene.snapshot")
        visible = {"current": 8, "max": 15, "visible": True}
        hidden = {**visible, "current": 11, "visible": False}
        send(dm, "token.add", id="t", data={"name": "T", "health": visible})
        receive(dm, "op")
        with client.websocket_connect("/ws/playertoken") as player:
            assert receive(player, "scene.snapshot")["objects"][0]["data"]["health"] == visible
            send(player, "token.update", id="t", patch={"name": "Nuevo nombre"})
            receive(dm, "op")
            receive(player, "op")

            send(dm, "batch", ops=[
                {"type": "token.health", "payload": {"id": "t", "health": hidden}},
                {"type": "token.hp", "payload": {"id": "t", "delta": 1.5}},
            ])
            assert receive(dm, "error")["opId"] == "batch"
            assert json.loads(state.objects["t"].data_json)["health"] == visible

            send(dm, "batch", ops=[
                {"type": "token.hp", "payload": {"id": "t", "current": 14}},
                {"type": "token.health", "payload": {"id": "t", "health": hidden}},
                {"type": "token.duplicate", "payload": {"id": "t", "newId": "dm-copy"}},
            ])
            private = receive(dm, "op")["op"]["payload"]["ops"]
            public = receive(player, "op")["op"]["payload"]["ops"]
            assert private[2]["payload"]["data"]["health"] == hidden
            assert [sub["payload"]["health"] for sub in public[:2]] == [None, None]
            assert "health" not in public[2]["payload"]["data"]

            send(player, "undo")
            restore = receive(dm, "op")["op"]
            assert restore["type"] == "token.restore"
            assert "health" not in restore["payload"]["data"]
            receive(player, "op")
            assert json.loads(state.objects["t"].data_json) == {"name": "T", "health": hidden}

            send(player, "token.duplicate", id="t", newId="player-copy")
            assert "health" not in receive(dm, "op")["op"]["payload"]["data"]
            assert "health" not in receive(player, "op")["op"]["payload"]["data"]

            send(dm, "undo")
            receive(dm, "op")
            receive(player, "op")
            assert "dm-copy" not in state.objects
            assert json.loads(state.objects["t"].data_json)["health"] == visible


def test_health_adjustments_use_latest_value_and_respect_visibility(campaign):
    with TestClient(create_app()) as client, client.websocket_connect("/ws/dmtoken") as dm:
        receive(dm, "scene.snapshot")
        health = {"current": 20, "max": 20, "visible": True}
        send(dm, "token.add", id="t", data={"health": health})
        receive(dm, "op")
        with client.websocket_connect("/ws/playertoken") as player:
            receive(player, "scene.snapshot")
            for invalid in ({"delta": True}, {"delta": 0}, {"delta": 2**53}, {"current": 2, "delta": -1}, {}):
                send(player, "token.hp", id="t", **invalid)
                receive(player, "error")

            send(player, "token.hp", id="t", delta=-3)
            send(dm, "token.hp", id="t", delta=-5)
            private = [receive(dm, "op")["op"]["payload"] for _ in range(2)]
            public = [receive(player, "op")["op"]["payload"] for _ in range(2)]
            assert public == private
            assert private[0]["current"] in (15, 17)
            assert private[1] == {"id": "t", "current": 12}

            for kind, payload, expected in [
                ("token.hp", {"id": "t", "delta": 50}, 20),
                ("token.hp", {"id": "t", "delta": -50}, 0),
                ("undo", {}, 20),
                ("redo", {}, 0),
            ]:
                send(player, kind, **payload)
                assert receive(dm, "op")["op"]["payload"] == {"id": "t", "current": expected}
                assert receive(player, "op")["op"]["payload"] == {"id": "t", "current": expected}

            send(dm, "token.health", id="t", health={**health, "visible": False})
            receive(dm, "op")
            receive(player, "op")
            send(player, "token.hp", id="t", delta=-4)
            receive(player, "error")
            send(dm, "token.hp", id="t", delta=-4)
            assert receive(dm, "op")["op"]["payload"]["current"] == 16
            assert receive(player, "op")["op"]["payload"] == {"id": "t", "health": None}
            send(dm, "undo")
            assert receive(dm, "op")["op"]["payload"]["current"] == 20
            assert receive(player, "op")["op"]["payload"] == {"id": "t", "health": None}

            send(dm, "batch", ops=[
                {"type": "token.hp", "payload": {"id": "t", "delta": -5}},
                {"type": "token.health", "payload": {"id": "t", "health": {**health, "current": 8}}},
            ])
            private = receive(dm, "op")["op"]["payload"]["ops"]
            public = receive(player, "op")["op"]["payload"]["ops"]
            assert private[0]["payload"]["current"] == 15
            assert public[0]["payload"]["current"] == 8
            assert public[1]["payload"]["health"]["current"] == 8
