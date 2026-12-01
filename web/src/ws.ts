/** Cliente WebSocket: reconexión con backoff, cola de ops hasta el snapshot. */

import { hasPermission, useStore } from "./store";
import type { DiceVisibility } from "./dice";
import type { Permission } from "./permissions";

function uuid(): string {
  return crypto.randomUUID();
}

class WSClient {
  private ws: WebSocket | null = null;
  private token = "";
  private queue: { text: string; sceneId?: string }[] = [];
  private reconnectDelay = 500;
  private closedByUser = false;

  connect(token: string, name: string, clientId: string) {
    this.token = token;
    this.closedByUser = false;
    this.queue = [];
    useStore.setState({ connected: false, snapshotReceived: false, sceneId: "", previousSceneId: null, scenePending: null, sceneNotice: null });
    useStore.setState({ fatalReason: null, diceRolls: [], diceUnread: 0, dicePendingId: null, diceError: null, diceAnimations: [], serverClockOffsetMs: 0,
      memberId: null, permissions: [], permissionMembers: [], permissionPending: null, permissionError: null, tunnelUrl: null });
    this.open(name, clientId);
  }

  disconnect() {
    this.closedByUser = true;
    this.ws?.close();
  }

  private open(name: string, clientId: string) {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const visible = document.visibilityState === "visible";
    const url = `${proto}://${location.host}/ws/${this.token}?name=${encodeURIComponent(
      name,
    )}&clientId=${encodeURIComponent(clientId)}&visible=${visible}`;
    const ws = new WebSocket(url);
    this.ws = ws;
    let heartbeatTimer: number | undefined;
    const reportVisibility = () => {
      if (ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({ type: "presence.visibility", payload: { visible: document.visibilityState === "visible" } }));
      }
    };

    ws.onopen = () => {
      if (this.ws !== ws || this.closedByUser) return;
      document.addEventListener("visibilitychange", reportVisibility);
      if (visible !== (document.visibilityState === "visible")) reportVisibility();
      this.reconnectDelay = 500;
      ws.send(JSON.stringify({ type: "heartbeat", sentAt: Date.now() }));
      heartbeatTimer = window.setInterval(() => {
        if (ws.readyState === WebSocket.OPEN) {
          ws.send(JSON.stringify({ type: "heartbeat", sentAt: Date.now() }));
        }
      }, 25000);
    };

    ws.onmessage = (ev) => {
      if (this.ws !== ws || this.closedByUser) return;
      let msg: any;
      try {
        msg = JSON.parse(ev.data);
      } catch {
        return;
      }
      const st = useStore.getState();

      if (msg.type === "scene.snapshot") {
        if (!st.snapshotReceived && typeof msg.serverTime === "number") {
          useStore.setState({ serverClockOffsetMs: msg.serverTime * 1000 - Date.now() });
        }
        st.applySnapshot(msg);
        // flush de ops encoladas pre-snapshot
        const queued = this.queue;
        this.queue = [];
        for (const entry of queued) {
          if (!entry.sceneId || entry.sceneId === msg.scene.id) ws.send(entry.text);
        }
        return;
      }
      // nunca procesar ops antes del snapshot (reconnect race)
      if (!useStore.getState().snapshotReceived) return;
      if (msg.sceneId && msg.sceneId !== st.sceneId) return;

      switch (msg.type) {
        case "op":
          st.applyServerOp(msg.op);
          break;
        case "presence":
          st.applyPresence(msg.users);
          if (msg.permissionMembers) useStore.setState({ permissionMembers: msg.permissionMembers });
          break;
        case "permissions.update":
          useStore.setState({
            permissions: msg.permissions,
            permissionMembers: msg.permissionMembers ?? [],
            ...(msg.opId === st.permissionPending && { permissionPending: null, permissionError: null }),
            ...(st.role === "player" && !msg.permissions.includes("maps") && { backgroundUnlocked: false, placingLinkTo: null }),
            ...(st.role === "player" && !msg.permissions.includes("invite") && { tunnelUrl: null }),
          });
          break;
        case "presence.cursor":
          st.applyCursor(msg.clientId, msg.x, msg.y);
          break;
        case "ping":
          st.addPing(msg.x, msg.y, msg.name);
          break;
        case "dice.result":
          st.addDiceRoll(msg.roll);
          break;
        case "dice.error":
          if (msg.opId === st.dicePendingId) {
            useStore.setState({ dicePendingId: null, diceError: msg.reason });
          }
          break;
        case "camera":
          if (useStore.getState().followDm) {
            st.setCamera({ x: msg.x, y: msg.y, scale: msg.scale });
          }
          break;
        case "scene.switched":
          // el snapshot nuevo ya llegó antes de este mensaje
          break;
        case "scene.update":
          if (msg.scene.id === st.sceneId) st.setSceneUpdate(msg);
          break;
        case "library.update":
          st.setLibrary(msg.library);
          break;
        case "tunnel.url":
          st.setTunnelUrl(msg.url);
          break;
        case "error":
          if (msg.opId && msg.opId === st.scenePending?.opId) {
            useStore.setState({ scenePending: null, sceneNotice: msg.reason ?? "No se pudo cambiar de escena." });
          }
          if (msg.opId && msg.opId === st.permissionPending) {
            useStore.setState({ permissionPending: null, permissionError: msg.reason });
          }
          console.warn("op rechazada:", msg.reason);
          break;
        case "heartbeat":
          if (typeof msg.serverTime === "number" && typeof msg.sentAt === "number") {
            const now = Date.now();
            useStore.setState({ serverClockOffsetMs: msg.serverTime * 1000 - (msg.sentAt + now) / 2 });
          }
          break;
      }
    };

    ws.onclose = (ev) => {
      clearInterval(heartbeatTimer);
      document.removeEventListener("visibilitychange", reportVisibility);
      if (this.ws !== ws) return;
      const pendingRoll = useStore.getState().dicePendingId;
      useStore.setState({
        connected: false, snapshotReceived: false, users: [], cursors: {}, dicePendingId: null, diceAnimations: [],
        memberId: null, permissions: [], permissionMembers: [], permissionPending: null, permissionError: null,
        tunnelUrl: null, placingLinkTo: null, backgroundUnlocked: false,
        scenePending: null,
        ...(useStore.getState().scenePending && { sceneNotice: "Se cortó la conexión durante el cambio de escena." }),
        ...(pendingRoll ? { diceError: "Se cortó la conexión. Revisá el historial al reconectar para ver si llegó tu tirada." } : {}),
      });
      // cierres fatales: el server rechazó el link o la campaña dejó de
      // existir — reconectar sería un loop inútil
      if (ev.code === 4401 || ev.code === 4409) {
        this.closedByUser = true;
        useStore.setState({
          fatalReason:
            ev.code === 4401
              ? "Este link ya no es válido."
              : "La campaña ya no está disponible (pudo haber sido borrada).",
        });
        return;
      }
      if (!this.closedByUser) {
        setTimeout(() => {
          if (this.closedByUser || this.ws !== ws) return;
          // reconectar: el snapshot nuevo pisa el estado optimista
          const st = useStore.getState();
          this.open(st.name, st.clientId);
        }, this.reconnectDelay);
        this.reconnectDelay = Math.min(this.reconnectDelay * 2, 10000);
      }
    };
  }

  /** Encola si el snapshot todavía no llegó (reconnect race). */
  send(type: string, payload: Record<string, any> = {}, sourceSceneId = useStore.getState().sceneId) {
    const sceneId = type === "presence.rename" ? undefined : sourceSceneId;
    if (sceneId === "") return;
    const text = JSON.stringify({ type, opId: uuid(), sceneId, payload });
    if (this.ws?.readyState === WebSocket.OPEN && useStore.getState().snapshotReceived) {
      this.ws.send(text);
    } else if (type !== "cursor.move" && type !== "ping" && type !== "camera.sync") {
      this.queue.push({ text, sceneId });
    }
  }

  navigate(action: "view" | "gather", targetId: string) {
    const st = useStore.getState();
    if (st.scenePending || !st.scenes.some((s) => s.id === targetId)) return;
    if (action === "view" && st.sceneId === targetId) return;
    if (action === "gather" && !hasPermission(st, "navigate")) return;
    if (this.ws?.readyState !== WebSocket.OPEN || !st.snapshotReceived) {
      useStore.setState({ sceneNotice: "Esperá a que vuelva la conexión para cambiar de escena." });
      return;
    }
    const opId = uuid();
    useStore.setState({ scenePending: { opId, targetId, action }, sceneNotice: null });
    this.ws.send(JSON.stringify({ type: `scene.${action}`, opId, sceneId: st.sceneId, payload: { sceneId: targetId } }));
  }

  setPermission(memberId: string, permission: Permission, enabled: boolean) {
    const st = useStore.getState();
    if (st.role !== "dm" || st.permissionPending) return;
    if (this.ws?.readyState !== WebSocket.OPEN || !st.snapshotReceived) {
      useStore.setState({ permissionError: "Esperá a que vuelva la conexión." });
      return;
    }
    const opId = uuid();
    useStore.setState({ permissionPending: opId, permissionError: null });
    this.ws.send(JSON.stringify({ type: "permissions.set", opId, payload: { memberId, permission, enabled } }));
  }

  /** Las tiradas requieren conexión y nunca se encolan para más tarde. */
  rollDice(expression: string, label: string, visibility: DiceVisibility = "public") {
    const st = useStore.getState();
    if (this.ws?.readyState !== WebSocket.OPEN || !st.snapshotReceived) {
      useStore.setState({ diceError: "Esperá a estar conectado para tirar los dados." });
      return;
    }
    if (st.dicePendingId) return;
    const opId = uuid();
    useStore.setState({ dicePendingId: opId, diceError: null });
    this.ws.send(JSON.stringify({ type: "dice.roll", opId, payload: { expression, label, visibility } }));
  }
}

export const wsClient = new WSClient();

// ---- throttles de eventos de alta frecuencia (~30 Hz) -----------------------

const throttled = new Map<string, number>();

export function sendThrottled(key: string, type: string, payload: Record<string, any>) {
  const now = performance.now();
  const last = throttled.get(key) ?? 0;
  if (now - last < 33) return;
  throttled.set(key, now);
  wsClient.send(type, payload);
}
