import assert from "node:assert/strict";
import test, { afterEach, mock } from "node:test";
import { createImageClipboard } from "./imageClipboard";
import { useStore, type SceneObj } from "./store";
import { wsClient } from "./ws";

const mime = "application/x-whiteboard-images";
const initial = useStore.getState();
afterEach(() => { mock.restoreAll(); useStore.setState(initial, true); });

function setup() {
  useStore.setState({
    token: "session", sceneId: "scene1", connected: true, snapshotReceived: true,
    camera: { x: 100, y: -50, scale: 2 }, textEdit: null,
    library: { assets: [{ id: "asset", filename: "asset.webp", kind: "fill", uploadedBy: "Ana" }], characters: [], variants: [] },
  });
  const messages: { type: string; payload: any }[] = [];
  mock.method(wsClient, "send", (type: string, payload: any) => { messages.push({ type, payload }); });
  const errors: string[] = [];
  const clipboard = createImageClipboard(() => ({ width: 800, height: 600 }), (message) => errors.push(message));
  return { clipboard, messages, errors };
}

function event(data = new Map<string, string>(), files: File[] = [], target: object | null = null) {
  let prevented = false;
  return {
    data, prevented: () => prevented,
    value: {
      target, preventDefault: () => { prevented = true; },
      clipboardData: {
        getData: (type: string) => data.get(type) ?? "",
        setData: (type: string, value: string) => data.set(type, value),
        items: files.map((file) => ({ kind: "file", type: file.type, getAsFile: () => file })),
      },
    } as unknown as ClipboardEvent,
  };
}

const image: SceneObj = { id: "original", type: "image", z: 5, owner: "other", data: {
  url: "/assets/asset.webp", x: 10, y: 20, w: 100, h: 60, rotation: 45, scaleX: 2, opacity: 0.7,
} };

test("copiar y pegar selección conserva transformaciones, apilado y separaciones con IDs nuevos y un batch", async () => {
  const { clipboard, messages } = setup();
  try {
    const token: SceneObj = { id: "token", type: "token", z: 1, owner: "other", data: {
      asset_id: "asset", x: 210, y: 120, size_cells: 2, rotation: 90, badges: [{ emoji: "🔥" }],
    } };
    useStore.setState({ objects: { original: image, token }, selection: ["original", "token"] });
    const copied = event();
    clipboard.copy(copied.value);
    assert.ok(copied.prevented());
    assert.ok(!copied.data.get(mime)?.includes("session"));
    // Sigue siendo una copia aunque se edite o borre el original después de Ctrl+C.
    useStore.setState({ objects: {} });
    await clipboard.paste(event(copied.data).value);
    assert.equal(messages.length, 1);
    assert.equal(messages[0].type, "batch");
    const [a, b] = messages[0].payload.ops;
    assert.equal(a.type, "token.add");
    assert.equal(b.type, "image.add");
    assert.notEqual(a.payload.id, token.id);
    assert.notEqual(b.payload.id, image.id);
    assert.equal(b.payload.data.rotation, 45);
    assert.equal(b.payload.data.scaleX, 2);
    assert.equal(b.payload.data.opacity, 0.7);
    assert.deepEqual(a.payload.data.badges, token.data.badges);
    assert.equal(a.payload.data.x - b.payload.data.x, 200);
    assert.equal(a.payload.data.y - b.payload.data.y, 100);
    assert.equal(image.data.x, 10);
    assert.equal(useStore.getState().tool, "select");
    assert.deepEqual(useStore.getState().selection, [a.payload.id, b.payload.id]);
    await clipboard.paste(event(copied.data).value);
    assert.equal(messages[1].payload.ops[1].payload.data.x - b.payload.data.x, 12);
  } finally { clipboard.dispose(); }
});

test("no intercepta texto, formularios, contenteditable ni el editor inline", async () => {
  const { clipboard, messages } = setup();
  try {
    useStore.setState({ objects: { original: image }, selection: [image.id] });
    for (const target of [{ tagName: "INPUT" }, { tagName: "TEXTAREA" }, { tagName: "SELECT" }, { isContentEditable: true }]) {
      const e = event(new Map([[mime, "invalid"]]), [], target);
      clipboard.copy(e.value);
      await clipboard.paste(e.value);
      assert.equal(e.prevented(), false);
    }
    const text = event(new Map([["text/plain", "hola"]]));
    await clipboard.paste(text.value);
    assert.equal(text.prevented(), false);
    useStore.setState({ textEdit: { worldX: 0, worldY: 0, value: "" } });
    const e = event();
    clipboard.copy(e.value);
    assert.equal(e.prevented(), false);
    assert.equal(messages.length, 0);
  } finally { clipboard.dispose(); }
});

test("rechaza referencias de otra campaña y datos inválidos sin crear objetos", async () => {
  const { clipboard, messages, errors } = setup();
  try {
    for (const raw of ["{", JSON.stringify({ version: 1, images: [{ type: "image", data: {} }] }),
      JSON.stringify({ version: 1, images: [{ type: "image", data: { ...image.data, url: "/assets/foreign.webp" } }] })]) {
      await clipboard.paste(event(new Map([[mime, raw]])).value);
      assert.ok(errors[errors.length - 1]);
    }
    assert.equal(messages.length, 0);
  } finally { clipboard.dispose(); }
});

function imageFile() {
  return Object.assign(new Blob(["image"], { type: "image/png" }), { name: "captura.png" }) as File;
}

function mockImageLoad() {
  const previous = Object.getOwnPropertyDescriptor(globalThis, "Image");
  Object.defineProperty(globalThis, "Image", { configurable: true, value: class {
    naturalWidth = 1600;
    naturalHeight = 800;
    onload?: () => void;
    set src(_value: string) { queueMicrotask(() => this.onload?.()); }
  } });
  return () => {
    if (previous) Object.defineProperty(globalThis, "Image", previous);
    else Reflect.deleteProperty(globalThis, "Image");
  };
}

test("pega una captura por el upload existente, ajustada al zoom y centro de la vista", async () => {
  const { clipboard, messages } = setup();
  const restoreImage = mockImageLoad();
  const fetchMock = mock.method(globalThis, "fetch", async () => new Response(JSON.stringify({ id: "asset", filename: "asset.webp" })));
  try {
    const e = event(new Map([["text/html", "<img>"]]), [imageFile()]);
    await clipboard.paste(e.value);
    assert.ok(e.prevented());
    const [url, options] = fetchMock.mock.calls[0].arguments as [string, RequestInit];
    assert.ok(url.includes("kind=fill"));
    assert.ok(options.body instanceof FormData);
    const [op] = messages[0].payload.ops;
    assert.equal(op.type, "image.add");
    assert.equal(op.payload.data.w, 240);
    assert.equal(op.payload.data.h, 120);
    assert.equal(op.payload.data.x + 120, 150);
    assert.equal(op.payload.data.y + 60, 175);
    assert.equal(op.payload.data.url, "/assets/asset.webp");
  } finally { clipboard.dispose(); restoreImage(); }
});

test("soltar archivos centra las imágenes bajo el puntero y agrupa el arrastre en un solo undo", async () => {
  const { clipboard, messages } = setup();
  const restoreImage = mockImageLoad();
  mock.method(globalThis, "fetch", async () => new Response(JSON.stringify({ filename: "asset.webp" })));
  try {
    const textFile = new Blob(["hola"], { type: "text/plain" });
    const transfer = { files: [imageFile(), textFile, imageFile()] } as unknown as DataTransfer;
    await clipboard.drop(transfer, { x: 160, y: 250 });
    assert.equal(messages.length, 1);
    assert.equal(messages[0].type, "batch");
    const images = messages[0].payload.ops;
    assert.equal(images.length, 2);
    const [first, second] = images.map((op: { payload: { data: SceneObj["data"] } }) => op.payload.data);
    assert.equal(first.x + first.w / 2, 30);
    assert.equal(first.y + first.h / 2, 150);
    assert.equal(second.x - first.x, 12);
    assert.equal(second.y - first.y, 12);
  } finally { clipboard.dispose(); restoreImage(); }
});

test("un upload pendiente se cancela al cambiar escena, desconectar o desmontar", async () => {
  for (const invalidate of [
    (_dispose: () => void) => { useStore.setState({ sceneId: "scene2" }); useStore.setState({ sceneId: "scene1" }); },
    (_dispose: () => void) => { useStore.setState({ connected: false }); },
    (dispose: () => void) => dispose(),
  ]) {
    const { clipboard, messages } = setup();
    let complete!: (response: Response) => void;
    mock.method(globalThis, "fetch", () => new Promise<Response>((resolve) => { complete = resolve; }));
    const pending = clipboard.paste(event(new Map(), [imageFile()]).value);
    try {
      invalidate(clipboard.dispose);
      complete(new Response(JSON.stringify({ filename: "asset.webp" })));
      await pending;
      assert.equal(messages.length, 0);
    } finally { clipboard.dispose(); }
  }
});

test("los errores de subida y el límite de 10 MB se muestran sin insertar objetos", async () => {
  const { clipboard, messages, errors } = setup();
  const fetchMock = mock.method(globalThis, "fetch", async () => new Response(JSON.stringify({ detail: "imagen inválida" }), { status: 400 }));
  try {
    await clipboard.paste(event(new Map(), [imageFile()]).value);
    assert.equal(errors[errors.length - 1], "imagen inválida");
    const file = imageFile();
    Object.defineProperty(file, "size", { value: 10 * 1024 * 1024 + 1 });
    await clipboard.paste(event(new Map(), [file]).value);
    assert.match(errors[errors.length - 1], /10 MB/);
    assert.equal(fetchMock.mock.callCount(), 1);
    assert.equal(messages.length, 0);
  } finally { clipboard.dispose(); }
});
