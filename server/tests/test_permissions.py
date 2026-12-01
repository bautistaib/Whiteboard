from fastapi.testclient import TestClient

from app import config, permissions, ws
from app.main import create_app
from app.state import state


def receive(sock, kind):
    for _ in range(20):
        message = sock.receive_json()
        if message["type"] == kind:
            return message
        assert message["type"] != "error", message
    raise AssertionError(f"No llegó {kind}")


def grant(sock, member, key, enabled, op_id="change"):
    sock.send_json({"type": "permissions.set", "opId": op_id, "payload": {
        "memberId": member, "permission": key, "enabled": enabled,
    }})


def test_grants_follow_browser_and_campaign_through_reconnect_and_restart(campaign):
    with TestClient(create_app()) as client:
        with client.websocket_connect("/ws/dmtoken?name=DM") as dm:
            snapshot = receive(dm, "scene.snapshot")
            assert set(snapshot["permissions"]) == set(permissions.KEYS)
            assert snapshot["permissionMembers"] == []
            receive(dm, "presence")
            session = client.get("/api/session/playertoken")
            assert "Max-Age=" in session.headers["set-cookie"]
            cookie = client.cookies[permissions.COOKIE_NAME]
            member = permissions.member_id("camp1", cookie)
            with client.websocket_connect("/ws/playertoken?name=Ana&clientId=same") as player:
                first = receive(player, "scene.snapshot")
                assert first["permissions"] == []
                assert "permissionMembers" not in first
                assert first["you"]["memberId"] == member
                assert receive(dm, "presence")["permissionMembers"] == [
                    {"id": member, "name": "Ana", "online": True, "permissions": []},
                ]
                grant(player, member, "scenes", True)
                assert receive(player, "error")["opId"] == "change"
                state.tunnel_url = "https://test.example"
                for key in ["scenes", "invite"]:
                    grant(dm, member, key, True, op_id=key)
                    update = receive(dm, "permissions.update")
                    assert update["opId"] == key
                    assert key in receive(player, "permissions.update")["permissions"]
                assert receive(player, "tunnel.url")["url"].endswith("/j/playertoken")
                grant(dm, member, "invite", False)
                assert receive(player, "permissions.update")["permissions"] == ["scenes"]
                assert receive(player, "tunnel.url")["url"] is None
                assert permissions.can("camp1", "player", cookie, "scenes")
                assert not permissions.can("other", "player", cookie, "scenes")
                player.send_json({"type": "presence.rename", "payload": {"name": "Berta"}})
                assert receive(dm, "presence")["permissionMembers"][0]["name"] == "Berta"
            assert receive(dm, "presence")["permissionMembers"] == [
                {"id": member, "name": "Berta", "online": False, "permissions": ["scenes"]},
            ]
        ws.rooms.clear()
        permissions._campaigns.clear()  # Simular un reinicio conservando los archivos.
        with client.websocket_connect("/ws/playertoken?name=Ana&clientId=new") as player:
            assert receive(player, "scene.snapshot")["permissions"] == ["scenes"]
        client.cookies.clear()
        client.get("/api/session/playertoken")
        with client.websocket_connect("/ws/playertoken?name=Ana&clientId=same") as other:
            assert receive(other, "scene.snapshot")["permissions"] == []
        with client.websocket_connect("/ws/dmtoken") as dm:
            grant(dm, member, "scenes", False)
            assert receive(dm, "permissions.update")["permissionMembers"] == []
        assert not permissions.can("camp1", "player", cookie, "scenes")


def test_grant_validation_and_disk_failure_preserve_saved_access(campaign, monkeypatch):
    with TestClient(create_app()) as client:
        client.get("/api/session/playertoken")
        with client.websocket_connect("/ws/playertoken") as player, client.websocket_connect("/ws/dmtoken") as dm:
            member = receive(player, "scene.snapshot")["you"]["memberId"]
            for target, key, enabled in [(member, "invalid", True), ("missing", "maps", True), (member, "maps", 1)]:
                grant(dm, target, key, enabled)
                assert receive(dm, "error")["opId"] == "change"
            grant(dm, member, "maps", True)
            receive(dm, "permissions.update")
            path = config.DATA_DIR / "permissions" / "camp1.json"
            before = path.read_bytes()

            def fail_replace(*args):
                raise OSError("disco lleno")

            monkeypatch.setattr(permissions.os, "replace", fail_replace)
            grant(dm, member, "maps", False)
            assert receive(dm, "error")["opId"] == "change"
            assert path.read_bytes() == before
            assert permissions.records("camp1")[member]["permissions"] == ["maps"]
            assert list(path.parent.iterdir()) == [path]
