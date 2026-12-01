import assert from "node:assert/strict";
import { afterEach, beforeEach, test } from "node:test";
import { useStore } from "./store";
import { wsClient } from "./ws";

class TestSocket {
  static OPEN = 1;
  static current: TestSocket;
  readyState = TestSocket.OPEN;
  messages: { type: string; sceneId?: string; opId: string; payload: Record<string, any> }[] = [];
  onmessage?: (event: { data: string }) => void;
  constructor() { TestSocket.current = this; }
  send(text: string) { this.messages.push(JSON.parse(text)); }
  receive(msg: object) { this.onmessage?.({ data: JSON.stringify(msg) }); }
  close() {}
}

const originalState = useStore.getState();
const globals = { WebSocket: TestSocket, location: { host: "localhost", protocol: "http:" }, document: { visibilityState: "visible" } };
const previous = Object.getOwnPropertyDescriptors(globalThis);
beforeEach(() => {
  for (const [name, value] of Object.entries(globals)) {
    Object.defineProperty(globalThis, name, { value, configurable: true });
  }
  wsClient.connect("token", "Ana", "ana");
});
afterEach(() => {
  wsClient.disconnect();
  useStore.setState(originalState, true);
  for (const name of Object.keys(globals)) {
    if (previous[name]) Object.defineProperty(globalThis, name, previous[name]);
    else Reflect.deleteProperty(globalThis, name);
  }
});

const scenes = ["Puerto", "Castillo"].map((name, i) => ({ id: name, name, isActive: i === 0 }));
function snapshot(sceneId: string, fields: Record<string, unknown> = {}) {
  TestSocket.current.receive({
    type: "scene.snapshot", campaign: { name: "Mesa" }, scene: { id: sceneId, name: sceneId, grid: {} },
    scenes, users: [], objects: [], library: {}, ...fields,
  });
}

test("un jugador navega por su cuenta, espera confirmación y puede volver a la vista anterior", () => {
  const socket = TestSocket.current;
  snapshot("Puerto");
  wsClient.navigate("gather", "Puerto");
  assert.equal(socket.messages.length, 0);
  wsClient.navigate("view", "Castillo");
  wsClient.navigate("view", "Castillo");
  assert.equal(socket.messages.length, 1);
  const [view] = socket.messages;
  assert.equal(view.type, "scene.view");
  assert.equal(view.sceneId, "Puerto");
  assert.equal(view.payload.sceneId, "Castillo");
  assert.equal(useStore.getState().sceneId, "Puerto");
  socket.receive({ type: "error", opId: "anterior", reason: "falló otra operación" });
  assert.equal(useStore.getState().scenePending?.opId, view.opId);
  snapshot("Castillo", { reason: "view", opId: view.opId });
  assert.equal(useStore.getState().sceneId, "Castillo");
  assert.equal(useStore.getState().previousSceneId, "Puerto");
  assert.equal(useStore.getState().scenePending, null);
});

test("reunir exige el grant y confirma al recibir el snapshot; un rechazo libera el control", () => {
  const socket = TestSocket.current;
  snapshot("Castillo", { permissions: ["navigate"] });
  wsClient.navigate("gather", "Castillo");
  assert.equal(socket.messages[0].type, "scene.gather");
  assert.equal(useStore.getState().sceneNotice, null);
  socket.receive({ type: "error", opId: socket.messages[0].opId, reason: "Permiso revocado" });
  assert.equal(useStore.getState().scenePending, null);
  assert.equal(useStore.getState().sceneNotice, "Permiso revocado");
  wsClient.navigate("gather", "Castillo");
  snapshot("Castillo", { reason: "gather", opId: socket.messages[1].opId });
  assert.match(useStore.getState().sceneNotice ?? "", /reunida en «Castillo»/);
});

test("una escena eliminada limpia interacciones, cursores y operaciones encoladas de esa escena", () => {
  const socket = TestSocket.current;
  snapshot("Castillo");
  useStore.setState({
    contextMenu: { objId: "viejo", x: 1, y: 2 }, selection: ["viejo"],
    textEdit: { worldX: 1, worldY: 0, value: "borrador" }, cursors: { otro: { x: 1, y: 2, name: "Luis" } },
  });
  socket.readyState = 0;
  wsClient.send("text.add", { id: "viejo" });
  wsClient.send("presence.rename", { name: "Ana" });
  socket.readyState = TestSocket.OPEN;
  snapshot("Puerto", { reason: "delete", scenes: [scenes[0]] });
  assert.deepEqual(socket.messages.map((m) => m.type), ["presence.rename"]);
  const st = useStore.getState();
  assert.equal(st.previousSceneId, null);
  assert.equal(st.contextMenu, null);
  assert.equal(st.textEdit, null);
  assert.deepEqual(st.selection, []);
  assert.deepEqual(st.cursors, {});
  socket.receive({ type: "op", sceneId: "Castillo", op: { type: "text.add", payload: { id: "viejo", data: {} } } });
  assert.deepEqual(useStore.getState().objects, {});
  wsClient.send("undo");
  assert.equal(socket.messages[1].sceneId, "Puerto");
});

test("al salir un compañero de mi escena desaparece su cursor y sigue en la lista de la mesa", () => {
  const socket = TestSocket.current;
  snapshot("Puerto");
  const user = { clientId: "otro", name: "Luis", role: "player", visibleTabs: 1, sceneId: "Puerto" };
  socket.receive({ type: "presence", users: [user] });
  socket.receive({ type: "presence.cursor", sceneId: "Puerto", clientId: user.clientId, x: 9, y: 12 });
  assert.ok(useStore.getState().cursors.otro);
  socket.receive({ type: "presence", users: [{ ...user, sceneId: "Castillo" }] });
  assert.equal(useStore.getState().users[0].sceneId, "Castillo");
  assert.deepEqual(useStore.getState().cursors, {});
});
