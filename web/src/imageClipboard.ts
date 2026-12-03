import { uploadImage } from "./api";
import { useStore, type SceneObj } from "./store";
import { wsClient } from "./ws";
import { objectBounds } from "./components/objectBounds";

const MIME = "application/x-whiteboard-images";
const MAX_IMAGES = 16; // límite de sub-ops del servidor; un pegado = un undo
const MAX_BYTES = 10 * 1024 * 1024;
type ClipboardImage = Pick<SceneObj, "type" | "data">;
interface Viewport { width: number; height: number }

/** No interceptar el portapapeles de formularios ni del editor de texto inline. */
export function isEditing(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null;
  return !!el && (el.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName));
}

function imageSize(url: string): Promise<{ width: number; height: number }> {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve({ width: img.naturalWidth, height: img.naturalHeight });
    img.onerror = () => reject(new Error("No se pudo cargar la imagen."));
    img.src = url;
  });
}

/** Eventos nativos: funciona también por HTTP en una mesa local, sin permisos de lectura. */
export function createImageClipboard(
  viewport: () => Viewport,
  reportError: (message: string) => void,
) {
  let active = true;
  let previousPaste = "";
  let pasteCount = 0;
  // Invalida uploads pendientes incluso si se sale de una escena y se vuelve a ella.
  let generation = 0;
  const unsubscribe = useStore.subscribe((next, prev) => {
    if (next.sceneRevision !== prev.sceneRevision || next.sceneId !== prev.sceneId ||
        next.scenePending !== prev.scenePending || next.token !== prev.token || !next.connected) generation++;
  });
  const ready = () => {
    const st = useStore.getState();
    return active && st.connected && st.snapshotReceived && !st.textEdit && !st.scenePending;
  };
  const fail = (err: unknown) => {
    if (active) reportError(err instanceof Error ? err.message : "No se pudo agregar la imagen.");
  };

  const copy = (e: ClipboardEvent) => {
    if (!ready() || isEditing(e.target) || !e.clipboardData) return;
    if (typeof window !== "undefined" && window.getSelection()?.toString()) return;
    const st = useStore.getState();
    const images = st.selection.map((id) => st.objects[id])
      .filter((o) => o && (o.type === "image" || o.type === "token"))
      .sort((a, b) => a.z - b.z)
      .map(({ type, data }) => ({ type, data }));
    if (!images.length) return;
    if (images.length > MAX_IMAGES) {
      reportError("Podés copiar hasta 16 imágenes o tokens a la vez.");
      return;
    }
    e.clipboardData.setData(MIME, JSON.stringify({ version: 1, images }));
    e.preventDefault();
    previousPaste = "";
    reportError("");
  };

  const addImages = (images: ClipboardImage[]) => {
    if (!images.length) return;
    const st = useStore.getState();
    const ops = images.map(({ type, data }) => {
      const copied = { ...data };
      if (type === "token" && st.role !== "dm") delete copied.health;
      return { type: `${type}.add`, payload: { id: crypto.randomUUID(), data: copied } };
    });
    // Se espera el eco autoritativo; no quedan objetos fantasma ante un rechazo.
    wsClient.send("batch", { ops });
    st.setTool("select");
    st.setSelection(ops.map((op) => op.payload.id));
    st.setContextMenu(null);
  };

  // El punto de destino usa píxeles de la vista, tanto para soltar como para pegar.
  const importFiles = async (files: File[], point?: { x: number; y: number }) => {
    if (!ready() || !files.length) return;
    const { token, camera } = useStore.getState();
    const view = viewport();
    const center = {
      x: ((point?.x ?? view.width / 2) - camera.x) / camera.scale,
      y: ((point?.y ?? view.height / 2) - camera.y) / camera.scale,
    };
    const started = generation;
    const current = () => ready() && generation === started;
    try {
      if (files.length > MAX_IMAGES) throw new Error("Podés agregar hasta 16 imágenes a la vez.");
      if (files.some((file) => file.size > MAX_BYTES)) throw new Error("La imagen supera el límite de 10 MB.");
      reportError("");
      const images: ClipboardImage[] = [];
      for (const file of files) {
        if (!current()) return;
        const up = await uploadImage(token, file, { kind: "fill", name: file.name, filename: file.name });
        if (!current()) return;
        const url = `/assets/${up.filename}`;
        // Medir el WebP recomprimido por el servidor (máx. 4096 px).
        const { width, height } = await imageSize(url);
        if (!current()) return;
        const fit = Math.min(1, view.width * 0.6 / camera.scale / width, view.height * 0.6 / camera.scale / height);
        const w = width * fit, h = height * fit;
        const offset = images.length * 24 / camera.scale;
        images.push({ type: "image", data: { url, x: center.x - w / 2 + offset, y: center.y - h / 2 + offset, w, h } });
      }
      addImages(images);
    } catch (err) { if (current()) fail(err); }
  };

  const drop = (transfer: DataTransfer, point: { x: number; y: number }) =>
    importFiles(Array.from(transfer.files).filter((file) => file.type.startsWith("image/")), point);

  const paste = async (e: ClipboardEvent) => {
    if (!ready() || isEditing(e.target) || !e.clipboardData) return;
    const st = useStore.getState();
    const view = viewport();
    const camera = { ...st.camera };
    const center = {
      x: (view.width / 2 - camera.x) / camera.scale,
      y: (view.height / 2 - camera.y) / camera.scale,
    };
    const raw = e.clipboardData.getData(MIME);
    if (raw) {
      e.preventDefault();
      try {
        if (raw.length > 128 * 1024) throw new Error("La selección copiada es demasiado grande.");
        const parsed = JSON.parse(raw);
        const images: ClipboardImage[] = parsed.images;
        if (parsed.version !== 1 || !Array.isArray(images) || !images.length || images.length > MAX_IMAGES ||
          images.some((o) => !o || !["image", "token"].includes(o.type) || !o.data || typeof o.data !== "object" ||
            !Number.isFinite(o.data.x) || !Number.isFinite(o.data.y))) {
          throw new Error("El portapapeles no contiene una selección válida.");
        }
        // No reutilizar referencias a assets de otra campaña o ya borrados.
        if (images.some((o) => !st.library.assets.some((a) => o.type === "image"
          ? o.data.url === `/assets/${a.filename}` : o.data.asset_id === a.id))) {
          throw new Error("Las imágenes copiadas ya no están en la biblioteca de esta campaña.");
        }
        const bounds = images.map((o) => objectBounds({ ...o, id: "", owner: "", z: 0 }, st.grid.cellSize));
        const cx = (Math.min(...bounds.map((b) => b.minX)) + Math.max(...bounds.map((b) => b.maxX))) / 2;
        const cy = (Math.min(...bounds.map((b) => b.minY)) + Math.max(...bounds.map((b) => b.maxY))) / 2;
        pasteCount = raw === previousPaste ? pasteCount + 1 : 0;
        previousPaste = raw;
        const offset = pasteCount * 24 / camera.scale;
        addImages(images.map(({ type, data }) => ({
          type, data: { ...data, x: data.x + center.x - cx + offset, y: data.y + center.y - cy + offset },
        })));
        reportError("");
      } catch (err) { fail(err); }
      return;
    }

    // Priorizar archivos de imagen frente al HTML/texto que también copian los navegadores.
    const files = Array.from(e.clipboardData.items)
      .filter((item) => item.kind === "file" && item.type.startsWith("image/"))
      .map((item) => item.getAsFile()).filter((file): file is File => file !== null);
    if (!files.length) return;
    e.preventDefault();
    await importFiles(files);
  };

  return { copy, paste, drop, dispose: () => { active = false; unsubscribe(); } };
}
