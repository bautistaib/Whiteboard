"""App factory: estáticos, REST, WebSocket, startup (DB + túnel)."""

from __future__ import annotations

import asyncio
import json
import logging
import secrets
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import BackgroundTasks, FastAPI, File, HTTPException, Query, Request, Response, UploadFile, WebSocket
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import config, db, permissions, uploads, ws
from .grid import GridConfig
from .state import state
from .tunnel import tunnel_manager
from .undo import undo_manager

log = logging.getLogger("main")

WEB_DIST = Path(__file__).resolve().parent.parent / "web_dist"


async def _remove_asset_file(path: Path) -> None:
    # Una descarga en curso puede mantener abierto el WebP en Windows.
    for delay in (0.05, 0.2, 0.5, 1.0, 2.0):
        try:
            path.unlink(missing_ok=True)
            return
        except PermissionError:
            await asyncio.sleep(delay)
    try:
        path.unlink(missing_ok=True)
    except OSError:
        log.exception("No se pudo retirar el archivo de biblioteca %s", path.name)


class CreateCampaign(BaseModel):
    name: str = "Mi campaña"
    # token de DM de una campaña existente (prueba de que ya sos DM del server)
    dm: str = ""


def _is_dm_token(token: str) -> bool:
    resolved = state.resolve_token(token) if isinstance(token, str) and token else None
    return resolved is not None and resolved[1] == "dm"


def _is_local_request(request: Request) -> bool:
    """True si el request NO vino por el túnel de Cloudflare.

    El edge de Cloudflare siempre agrega headers Cf-* (y pisa los que pueda
    mandar el cliente), así que su ausencia garantiza tráfico directo: el DM
    en su PC (o alguien de su red local, que ya es confianza física).
    La IP origen no sirve para discriminar: cloudflared conecta desde
    127.0.0.1 igual que un navegador local.
    """
    return "cf-connecting-ip" not in request.headers and "cf-ray" not in request.headers


def _can_manage_campaigns(request: Request, dm_token: str) -> bool:
    """Administrar campañas: tráfico local (el DM en su PC) o token de DM."""
    return _is_local_request(request) or _is_dm_token(dm_token)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    logging.basicConfig(level=logging.INFO)
    config.ensure_dirs()
    db.get_engine()
    state.load_from_db()
    state.load_settings()
    state.start_flush_loop()
    await tunnel_manager.start(ws.broadcast_tunnel_url)
    yield
    await tunnel_manager.stop()
    await state.stop_flush_loop()


def create_app() -> FastAPI:
    app = FastAPI(title="Whiteboard TTRPG", lifespan=lifespan)

    # ---- WebSocket ------------------------------------------------------
    @app.websocket("/ws/{token}")
    async def websocket_endpoint(
        ws_conn: WebSocket,
        token: str,
        name: str = Query(default="Anónimo"),
        clientId: str = Query(default=""),
        visible: bool = Query(default=True),
    ) -> None:
        await ws.handle_connection(ws_conn, token, name[:32] or "Anónimo", clientId or uuid.uuid4().hex, visible)

    # ---- REST: campañas y acceso -----------------------------------------
    @app.post("/api/campaigns")
    async def create_campaign(request: Request, body: CreateCampaign):
        # Libre para tráfico local (el DM en su PC) o con token de DM;
        # por el túnel (jugadores) solo con token de DM de una campaña previa.
        if state.campaigns and not _can_manage_campaigns(request, body.dm):
            raise HTTPException(status_code=403, detail="solo el DM puede crear campañas")
        campaign_id = uuid.uuid4().hex
        dm_token = secrets.token_urlsafe(16)
        player_token = secrets.token_urlsafe(16)
        campaign = db.Campaign(
            id=campaign_id,
            name=body.name.strip() or "Mi campaña",
            dm_token=dm_token,
            player_token=player_token,
            created_at=time.time(),
        )
        scene = db.Scene(
            id=uuid.uuid4().hex,
            campaign_id=campaign_id,
            name="Escena 1",
            grid_config_json=json.dumps(
                {**GridConfig().to_dict(), **state.default_grid}
            ),
            is_active=True,
            sort_order=0,
        )
        state.campaigns[campaign.id] = campaign
        state.tokens[dm_token] = (campaign_id, "dm")
        state.tokens[player_token] = (campaign_id, "player")
        state.scenes[scene.id] = scene
        state.mark_dirty(campaign)
        state.mark_dirty(scene)
        await state.flush()
        return {
            "dm_url": f"/dm/{dm_token}",
            "player_url": f"/j/{player_token}",
        }

    @app.get("/api/campaigns")
    async def list_campaigns(request: Request, dm: str = Query(default="")):
        """Lista de campañas existentes (para reabrir sin crear una nueva).

        Incluye los links de DM: solo visible desde tráfico local (el DM en
        su PC) o con un token de DM válido — los jugadores que abran la home
        por el túnel reciben 403.
        """
        campaigns = sorted(
            state.campaigns.values(), key=lambda c: c.created_at, reverse=True
        )
        if campaigns and not _can_manage_campaigns(request, dm):
            raise HTTPException(
                status_code=403, detail="solo el DM puede listar las campañas"
            )
        return [
            {
                "id": c.id,
                "name": c.name,
                "dm_url": f"/dm/{c.dm_token}",
                "player_url": f"/j/{c.player_token}",
                "created_at": c.created_at,
            }
            for c in campaigns
        ]

    @app.delete("/api/campaigns/{token}")
    async def delete_campaign(token: str, request: Request, cleanup: BackgroundTasks):
        """Borra una campaña y todo lo que contiene."""
        resolved = state.resolve_token(token)
        if resolved is None:
            raise HTTPException(status_code=404, detail="link inválido")
        campaign_id, role = resolved
        if not permissions.can(campaign_id, role, request.cookies.get(permissions.COOKIE_NAME), "deleteCampaign"):
            raise HTTPException(status_code=403, detail="Necesitás permiso para borrar esta campaña.")
        campaign = state.campaigns[campaign_id]

        permissions.forget_campaign(campaign_id)
        # cascada: objetos → escenas → variantes → personajes → assets (+archivos)
        scene_ids = {
            s.id for s in state.scenes.values() if s.campaign_id == campaign_id
        }
        for obj in [o for o in state.objects.values() if o.scene_id in scene_ids]:
            state.mark_deleted(obj)
            del state.objects[obj.id]
        for s in [s for s in state.scenes.values() if s.campaign_id == campaign_id]:
            state.mark_deleted(s)
            del state.scenes[s.id]
        char_ids = {
            c.id for c in state.characters.values() if c.campaign_id == campaign_id
        }
        for v in [v for v in state.variants.values() if v.character_id in char_ids]:
            state.mark_deleted(v)
            del state.variants[v.id]
        for c in [c for c in state.characters.values() if c.campaign_id == campaign_id]:
            state.mark_deleted(c)
            del state.characters[c.id]
        for a in [a for a in state.assets.values() if a.campaign_id == campaign_id]:
            state.mark_deleted(a)
            del state.assets[a.id]
            cleanup.add_task(_remove_asset_file, config.ASSETS_DIR / a.filename)
        state.mark_deleted(campaign)
        del state.campaigns[campaign_id]
        state.tokens.pop(campaign.dm_token, None)
        state.tokens.pop(campaign.player_token, None)
        undo_manager.clear_campaign(campaign_id)
        await state.flush()

        # cerrar la sala: la campaña deja de existir
        room = ws.rooms.pop(campaign_id, None)
        if room is not None:
            for conn in list(room.conns):
                try:
                    await conn.ws.close(code=4409)
                except Exception:  # noqa: BLE001 — ya estaba caída
                    pass
        return {"ok": True}

    @app.get("/api/settings")
    async def get_settings():
        return {"defaultGrid": state.default_grid}

    @app.post("/api/settings")
    async def save_settings(body: dict):
        if not _is_dm_token(body.get("dm", "")):
            raise HTTPException(status_code=403, detail="Solo el DM puede cambiar la grilla predeterminada.")
        state.save_settings(body.get("defaultGrid", {}))
        return {"ok": True}

    @app.get("/api/session/{token}")
    async def session_info(token: str, request: Request, response: Response):
        resolved = state.resolve_token(token)
        if resolved is None:
            raise HTTPException(status_code=404, detail="link inválido")
        campaign_id, role = resolved
        campaign = state.campaigns[campaign_id]
        permissions.ensure_cookie(request, response)
        return {"role": role, "campaignName": campaign.name}

    # ---- REST: uploads y biblioteca ---------------------------------------
    @app.post("/api/upload/{token}")
    async def upload_image(
        token: str,
        request: Request,
        response: Response,
        file: UploadFile = File(...),
        kind: str = Query(default="token"),
        name: str = Query(default=""),
        characterId: str = Query(default=""),
        variantLabel: str = Query(default=""),
        sizeCells: int = Query(default=1),
    ):
        resolved = state.resolve_token(token)
        if resolved is None:
            raise HTTPException(status_code=403, detail="link inválido")
        campaign_id, role = resolved
        if kind not in ("token", "map", "other", "fill"):
            raise HTTPException(status_code=400, detail="kind inválido")

        content = await file.read()
        if kind == "map" and not permissions.can(campaign_id, role, request.cookies.get(permissions.COOKIE_NAME), "maps"):
            raise HTTPException(status_code=403, detail="Necesitás permiso para subir mapas.")
        if kind == "token" and characterId:
            character = state.characters.get(characterId)
            if character is None or character.campaign_id != campaign_id:
                raise HTTPException(status_code=404, detail="Personaje inexistente.")
        try:
            filename = uploads.process_image(content, kind)
        except uploads.UploadError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        owner_id = permissions.member_id(campaign_id, permissions.ensure_cookie(request, response))
        asset = db.Asset(
            id=uuid.uuid4().hex,
            campaign_id=campaign_id,
            filename=filename,
            kind=kind,
            uploaded_by=f"member-v1:{owner_id}:{name}",
            created_at=time.time(),
        )
        state.assets[asset.id] = asset
        state.mark_dirty(asset)

        # Si viene characterId (o es token sin personaje), mantener el modelo
        # personaje+variantes: un asset suelto de token crea su personaje.
        character_id = characterId
        variant_id = ""
        if kind == "token":
            if not character_id:
                character = db.Character(
                    id=uuid.uuid4().hex,
                    campaign_id=campaign_id,
                    name=name or (file.filename or "Token"),
                )
                state.characters[character.id] = character
                state.mark_dirty(character)
                character_id = character.id
            variant = db.CharacterVariant(
                id=uuid.uuid4().hex,
                character_id=character_id,
                asset_id=asset.id,
                label=variantLabel or "Base",
                size_cells=max(1, sizeCells),
                sort_order=len(
                    [v for v in state.variants.values() if v.character_id == character_id]
                ),
            )
            state.variants[variant.id] = variant
            state.mark_dirty(variant)
            variant_id = variant.id

        await state.flush()
        await ws.broadcast_library(campaign_id)
        return {
            "id": asset.id,
            "filename": filename,
            "characterId": character_id,
            "variantId": variant_id,
        }

    @app.post("/api/characters/{token}/{character_id}/variants")
    async def add_variant(
        token: str,
        character_id: str,
        assetId: str = Query(...),
        label: str = Query(default=""),
        sizeCells: int = Query(default=1),
    ):
        resolved = state.resolve_token(token)
        if resolved is None:
            raise HTTPException(status_code=403, detail="link inválido")
        campaign_id, _role = resolved
        character = state.characters.get(character_id)
        asset = state.assets.get(assetId)
        if character is None or character.campaign_id != campaign_id:
            raise HTTPException(status_code=404, detail="personaje inexistente")
        if asset is None or asset.campaign_id != campaign_id:
            raise HTTPException(status_code=404, detail="asset inexistente")
        variant = db.CharacterVariant(
            id=uuid.uuid4().hex,
            character_id=character_id,
            asset_id=assetId,
            label=label or "Variante",
            size_cells=max(1, sizeCells),
            sort_order=len(
                [v for v in state.variants.values() if v.character_id == character_id]
            ),
        )
        state.variants[variant.id] = variant
        state.mark_dirty(variant)
        await state.flush()
        await ws.broadcast_library(campaign_id)
        return {"id": variant.id}

    @app.delete("/api/assets/{token}/{asset_id}")
    async def delete_asset(token: str, asset_id: str, request: Request, cleanup: BackgroundTasks):
        resolved = state.resolve_token(token)
        if resolved is None:
            raise HTTPException(status_code=403, detail="link inválido")
        campaign_id, role = resolved
        asset = state.assets.get(asset_id)
        if asset is None or asset.campaign_id != campaign_id:
            raise HTTPException(status_code=404, detail="asset inexistente")
        cookie = request.cookies.get(permissions.COOKIE_NAME)
        if not permissions.can(campaign_id, role, cookie, "library"):
            if not cookie or asset.uploader()[0] != permissions.member_id(campaign_id, cookie):
                raise HTTPException(status_code=403, detail="Necesitás permiso para borrar este recurso.")

        # borrar variantes que lo referencian (y personajes que queden vacíos)
        for variant in list(state.variants.values()):
            if variant.asset_id == asset_id:
                state.mark_deleted(variant)
                del state.variants[variant.id]
        for character in list(state.characters.values()):
            if character.campaign_id != campaign_id:
                continue
            remaining = [
                v for v in state.variants.values() if v.character_id == character.id
            ]
            if not remaining:
                state.mark_deleted(character)
                del state.characters[character.id]

        changed_scenes = []
        for scene in state.campaign_scenes(campaign_id):
            if scene.background_asset_id == asset_id:
                scene.background_asset_id = None
                state.mark_dirty(scene)
                changed_scenes.append(scene)
        state.mark_deleted(asset)
        del state.assets[asset_id]
        cleanup.add_task(_remove_asset_file, config.ASSETS_DIR / asset.filename)
        await state.flush()
        await ws.broadcast_library(campaign_id)
        room = ws.rooms.get(campaign_id)
        if room and changed_scenes:
            async with room.board_lock:
                for scene in changed_scenes:
                    if state.scenes.get(scene.id) is scene:
                        await ws.broadcast_scene_update(room, scene)
        return {"ok": True}

    # ---- assets en disco (inmutables: cache agresivo) ----------------------
    @app.get("/assets/{filename}")
    async def serve_asset(filename: str):
        if "/" in filename or "\\" in filename or ".." in filename:
            raise HTTPException(status_code=400, detail="filename inválido")
        path = config.ASSETS_DIR / filename
        if not path.exists() or not any(a.filename == filename for a in state.assets.values()):
            raise HTTPException(status_code=404, detail="no encontrado")
        return FileResponse(
            path,
            media_type="image/webp",
            headers={"Cache-Control": "public, max-age=31536000, immutable"},
        )

    # ---- estado del túnel (para el banner del DM) ---------------------------
    @app.get("/api/tunnel/{token}")
    async def tunnel_info(token: str, request: Request):
        resolved = state.resolve_token(token)
        if resolved is None:
            raise HTTPException(status_code=403, detail="link inválido")
        campaign_id, role = resolved
        if not permissions.can(campaign_id, role, request.cookies.get(permissions.COOKIE_NAME), "invite"):
            raise HTTPException(status_code=403, detail="Necesitás permiso para compartir el enlace.")
        campaign = state.campaigns[campaign_id]
        player_url = (
            f"{state.tunnel_url}/j/{campaign.player_token}" if state.tunnel_url else None
        )
        return {"url": state.tunnel_url, "player_url": player_url}

    # ---- frontend estático (SPA) --------------------------------------------
    if WEB_DIST.exists():
        from fastapi.staticfiles import StaticFiles

        app.mount(
            "/static",
            StaticFiles(directory=WEB_DIST / "static"),
            name="static",
        )

        @app.get("/{full_path:path}")
        async def spa_fallback(full_path: str):
            index = WEB_DIST / "index.html"
            if not index.exists():
                raise HTTPException(status_code=404, detail="frontend no buildeado")
            return FileResponse(index)

    return app


app = create_app()
