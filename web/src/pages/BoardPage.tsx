import { useEffect, useState } from "react";
import Board from "../components/Board";
import DicePanel from "../components/DicePanel";
import DiceSoundControl from "../components/DiceSoundControl";
import DiceOverlay from "../components/DiceOverlay";
import LibraryPanel from "../components/LibraryPanel";
import PermissionsPanel from "../components/PermissionsPanel";
import SceneTabs from "../components/SceneTabs";
import Toolbar, { TOOLS } from "../components/Toolbar";
import TunnelBanner from "../components/TunnelBanner";
import { gridFromConfig } from "../grid";
import { hasPermission, useStore, type Tool } from "../store";
import { canModifyObject } from "../objectAccess";
import { getTheme, setTheme, type Theme } from "../theme";
import { wsClient } from "../ws";

// derivado de TOOLS (Toolbar.tsx) para no duplicar las teclas
const TOOL_KEYS: Record<string, Tool> = Object.fromEntries(
  TOOLS.map((t) => [t.key.toLowerCase(), t.id]),
);
// herramientas solo disponibles con el modo avanzado (sus hotkeys se ignoran si está apagado)
const ADVANCED_TOOLS = new Set<Tool>(TOOLS.filter((t) => t.advanced).map((t) => t.id));

export default function BoardPage() {
  const token = useStore((s) => s.token);
  const name = useStore((s) => s.name);
  const clientId = useStore((s) => s.clientId);
  const connected = useStore((s) => s.connected);
  const campaignName = useStore((s) => s.campaignName);
  const role = useStore((s) => s.role);
  const tunnelUrl = useStore((s) => s.tunnelUrl);
  const invite = useStore((s) => hasPermission(s, "invite"));
  const tunnelBannerOpen = useStore((s) => s.tunnelBannerOpen);
  const setTunnelBannerOpen = useStore((s) => s.setTunnelBannerOpen);
  const users = useStore((s) => s.users);
  const scenes = useStore((s) => s.scenes);
  const revision = useStore((s) => s.sceneRevision);
  const sceneNotice = useStore((s) => s.sceneNotice);
  const watching = users.filter((u) => u.visibleTabs > 0).length;
  const visibleTabs = users.reduce((sum, u) => sum + u.visibleTabs, 0);
  const fatalReason = useStore((s) => s.fatalReason);
  const diceOpen = useStore((s) => s.diceOpen);
  const diceUnread = useStore((s) => s.diceUnread);
  const setDiceOpen = useStore((s) => s.setDiceOpen);
  const [rosterOpen, setRosterOpen] = useState(false);

  // name se omite de las deps a propósito: el rename viaja por
  // presence.rename y la reconexión lee el nombre fresco del store
  useEffect(() => {
    wsClient.connect(token, name, clientId);
    return () => wsClient.disconnect();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token, clientId]);

  // atajos de teclado globales
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement;
      if (target.tagName === "INPUT" || target.tagName === "TEXTAREA") return;
      const st = useStore.getState();
      if (st.scenePending) return;
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") {
        e.preventDefault();
        wsClient.send(e.shiftKey ? "redo" : "undo");
      } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "d") {
        e.preventDefault();
        duplicateSelection();
      } else if (e.key === "Delete" || e.key === "Backspace") {
        for (const id of st.selection) {
          const obj = st.objects[id];
          if (!canModifyObject(obj, st)) continue;
          wsClient.send(`${prefixOf(obj.type)}.remove`, { id });
        }
        st.setSelection([]);
      } else if (e.key === "Escape") {
        // Esc → modo agarrar (pan) y limpia selección
        st.setTool("pan");
        st.setSelection([]);
        st.setContextMenu(null);
      } else if (e.altKey && e.key === "ArrowLeft" && st.previousSceneId) {
        e.preventDefault();
        wsClient.navigate("view", st.previousSceneId);
      } else if (!e.ctrlKey && !e.metaKey && !e.altKey) {
        const t = TOOL_KEYS[e.key.toLowerCase()];
        if (t && (!ADVANCED_TOOLS.has(t) || st.advancedMode)) st.setTool(t);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  if (fatalReason) {
    return (
      <div className="home">
        <h1>Sesión terminada</h1>
        <p className="error">{fatalReason}</p>
      </div>
    );
  }

  return (
    <div className="board-page">
      <div className="topbar">
        <span className="campaign-name">{campaignName || "…"}</span>
        {role === "dm" && <span className="badge-dm">DM</span>}
        <span className="self-name">
          {name}
          <button className="mini" title="Cambiar tu nombre" onClick={renameSelf}>
            ✎
          </button>
        </span>
        <SceneTabs />
        <div className="roster">
          <button
            className="mini"
            title="Quiénes están conectados"
            aria-expanded={rosterOpen}
            aria-controls="roster-panel"
            disabled={!connected}
            onClick={() => setRosterOpen((v) => !v)}
          >
            👥 {connected ? `${users.length} en línea · ${watching} mirando` : "Sin conexión"}
          </button>
          {connected && rosterOpen && (
            <>
              <div className="context-overlay" onClick={() => setRosterOpen(false)} />
              <div className="roster-panel" id="roster-panel">
                <div className="roster-summary">
                  {visibleTabs} {visibleTabs === 1 ? "pestaña visible" : "pestañas visibles"}
                </div>
                {users.map((u) => (
                  <div key={u.clientId} className="roster-item">
                    <span>{u.name}</span>
                    {u.role === "dm" && <span className="badge-dm">DM</span>}
                    {u.clientId === clientId && <span className="muted">(vos)</span>}
                    <span className="roster-scene">{scenes.find((scene) => scene.id === u.sceneId)?.name}</span>
                    <span className="roster-status">{u.visibleTabs > 0 ? "Mirando" : "En segundo plano"}</span>
                  </div>
                ))}
              </div>
            </>
          )}
        </div>
        {invite && tunnelUrl && !tunnelBannerOpen && (
          <button className="mini" title="Mostrar el link para compartir" onClick={() => setTunnelBannerOpen(true)}>
            🔗 Link
          </button>
        )}
        <button
          id="dice-toggle"
          className={`mini dice-toggle ${diceOpen ? "active" : ""}`}
          aria-expanded={diceOpen}
          aria-controls="dice-panel"
          onClick={() => setDiceOpen(!diceOpen)}
        >
          🎲 Dados{diceUnread > 0 && <span className="dice-unread" aria-label={`${diceUnread} ${diceUnread === 1 ? "tirada nueva" : "tiradas nuevas"}`}>{diceUnread}</span>}
        </button>
        <PermissionsPanel />
        <DiceSoundControl />
        <ThemeToggle />
        <span className={`conn ${connected ? "ok" : "off"}`}>
          {connected ? "conectado" : "reconectando…"}
        </span>
      </div>
      <TunnelBanner />
      <div className="board-main">
        <Toolbar />
        <Board key={revision} />
        {sceneNotice && <div className="scene-notice" role="status">
          {sceneNotice}
          <button className="mini" aria-label="Cerrar aviso de escena" onClick={() => useStore.setState({ sceneNotice: null })}>✕</button>
        </div>}
        <LibraryPanel />
        <DicePanel />
        <DiceOverlay />
      </div>
    </div>
  );
}

/** Cambia el nombre propio: localStorage + store + aviso a la sala. */
export function renameSelf() {
  const st = useStore.getState();
  const next = window.prompt("Tu nombre", st.name)?.trim().slice(0, 32);
  if (!next || next === st.name) return;
  localStorage.setItem("ttrpg:name", next);
  st.setSession({ name: next });
  wsClient.send("presence.rename", { name: next });
}

/** Toggle de tema claro/oscuro (preferencia local, persistida en localStorage). */
function ThemeToggle() {
  const [theme, setThemeState] = useState<Theme>(getTheme());
  const toggle = () => {
    const next: Theme = theme === "dark" ? "light" : "dark";
    setTheme(next);
    setThemeState(next);
  };
  return (
    <button
      className="mini"
      title={theme === "dark" ? "Tema claro" : "Tema oscuro"}
      onClick={toggle}
    >
      {theme === "dark" ? "☀" : "🌙"}
    </button>
  );
}

export function prefixOf(objType: string): string {
  switch (objType) {
    case "token":
      return "token";
    case "path":
      return "draw";
    case "shape":
      return "shape";
    case "text":
      return "text";
    case "group":
      return "group";
    case "image":
      return "image";
    default:
      return "aoe";
  }
}

/** Ctrl+D: clona cada token seleccionado en una celda contigua libre. */
export function duplicateSelection() {
  duplicateTokens(useStore.getState().selection);
}

/**
 * Clona los tokens dados en celdas libres cercanas.
 * Las celdas se calculan con el GridSystem activo (snap/cellOf), así funciona
 * igual en grilla cuadrada y hexagonal; el set de ocupadas es compartido,
 * así dos clones nunca caen en la misma celda.
 */
export function duplicateTokens(ids: string[]) {
  const st = useStore.getState();
  const { grid, objects } = st;
  const g = gridFromConfig(grid);
  const cell = grid.cellSize;
  const keyOf = (p: { x: number; y: number }) => {
    const c = g.cellOf(p);
    return `${c[0]},${c[1]}`;
  };
  const occupied = new Set(
    Object.values(objects)
      .filter((o) => o.type === "token")
      .map((o) => keyOf({ x: o.data.x ?? 0, y: o.data.y ?? 0 })),
  );
  for (const id of ids) {
    const obj = objects[id];
    if (!obj || obj.type !== "token" || !canModifyObject(obj, st)) continue;
    const x = obj.data.x ?? 0;
    const y = obj.data.y ?? 0;
    // buscar la celda libre más cercana (anillos alrededor del token)
    let placed: { x: number; y: number } | null = null;
    outer: for (const ring of [1, 2, 3]) {
      for (let dx = -ring; dx <= ring; dx++) {
        for (let dy = -ring; dy <= ring; dy++) {
          if (Math.max(Math.abs(dx), Math.abs(dy)) !== ring) continue;
          const candidate = g.snap({ x: x + dx * cell, y: y + dy * cell });
          const key = keyOf(candidate);
          if (!occupied.has(key)) {
            placed = candidate;
            occupied.add(key);
            break outer;
          }
        }
      }
    }
    wsClient.send("token.duplicate", {
      id,
      newId: crypto.randomUUID(),
      x: placed?.x ?? x + cell,
      y: placed?.y ?? y,
    });
  }
}
