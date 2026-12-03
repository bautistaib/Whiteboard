import type Konva from "konva";
import { useRef } from "react";
import { Group, Image as KImage, Layer, Rect, Text } from "react-konva";
import { gridFromConfig } from "../grid";
import { isCurrentScene, sortedObjects, useStore, type SceneObj, type TokenHealth } from "../store";
import { sendThrottled, wsClient } from "../ws";
import { useAssetImage } from "./useImage";
import { eraseJustDragged } from "./eraseFlag";
import { registerNode } from "./nodeRegistry";
import { canEditTokenHealth, canModifyObject, useCanModify } from "../objectAccess";

function stopHealthPress(e: Konva.KonvaEventObject<MouseEvent | TouchEvent>) {
  if (!("button" in e.evt) || e.evt.button === 0) e.cancelBubble = true;
}

/** Capa de tokens (tope de la pila de capas). */
export default function TokenLayer() {
  const objects = useStore((s) => s.objects);
  const tokens = sortedObjects(objects).filter((o) => o.type === "token");
  // posiciones iniciales del grupo al arrastrar (multi-select group move)
  const groupStart = useRef<Record<string, { x: number; y: number }>>({});

  return (
    <Layer>
      {tokens.map((obj) => (
        <Token key={obj.id} obj={obj} groupStart={groupStart} />
      ))}
    </Layer>
  );
}

function Token({
  obj,
  groupStart,
}: {
  obj: SceneObj;
  groupStart: React.MutableRefObject<Record<string, { x: number; y: number }>>;
}) {
  const tool = useStore((s) => s.tool);
  const role = useStore((s) => s.role);
  const revision = useStore((s) => s.sceneRevision);
  const selected = useStore((s) => s.selection.includes(obj.id));
  const selection = useStore((s) => s.selection);
  const objects = useStore((s) => s.objects);
  const gridConfig = useStore((s) => s.grid);
  const canModify = useCanModify(obj);
  const setSelection = useStore((s) => s.setSelection);
  const toggleSelected = useStore((s) => s.toggleSelected);
  const updateObjectLocal = useStore((s) => s.updateObjectLocal);
  const assets = useStore((s) => s.library.assets);

  const d = obj.data;
  const health: TokenHealth | undefined = d.health;
  const sizePx = (d.size_cells ?? 1) * gridConfig.cellSize;
  const barWidth = Math.max(44, sizePx * 0.85);
  const healthRatio = health ? health.current / health.max : 0;
  const healthColor = healthRatio > 0.5 ? "#26754a" : healthRatio > 0.25 ? "#855408" : "#a63041";
  const asset = assets.find((a) => a.id === d.asset_id);
  const img = useAssetImage(asset?.filename);

  const draggable = tool === "select" && canModify;
  const isGroupLeader = selected && selection.length > 1;

  const onClick = (e: Konva.KonvaEventObject<MouseEvent>) => {
    if (e.evt.button !== 0) return;
    e.cancelBubble = true;
    if (tool === "eraser") {
      if (eraseJustDragged()) return;
      if (canModify) {
        useStore.getState().removeObjectLocal(obj.id);
        wsClient.send("token.remove", { id: obj.id });
      }
      return;
    }
    if (tool !== "select") return;
    if (e.evt.shiftKey) toggleSelected(obj.id);
    else if (!selected) setSelection([obj.id]);
  };

  const openHealthEditor = (e: Konva.KonvaEventObject<Event>) => {
    if ("button" in e.evt && e.evt.button !== 0) return;
    e.cancelBubble = true;
    const st = useStore.getState();
    const current = st.objects[obj.id];
    if (isCurrentScene(revision) && current?.data.health && canEditTokenHealth(current, st.role)) {
      st.setContextMenu({ objId: obj.id, view: "health" });
    }
  };

  const onDragStart = () => {
    groupStart.current = {};
    const ids = isGroupLeader ? selection : [obj.id];
    for (const id of ids) {
      const o = objects[id];
      if (o && o.type === "token" && canModifyObject(o)) {
        groupStart.current[id] = { x: o.data.x ?? 0, y: o.data.y ?? 0 };
      }
    }
  };

  const onDragMove = (e: Konva.KonvaEventObject<DragEvent>) => {
    if (!isCurrentScene(revision)) return;
    const pos = e.target.position();
    const start = groupStart.current[obj.id] ?? pos;
    const delta = { x: pos.x - start.x, y: pos.y - start.y };
    for (const [id, s] of Object.entries(groupStart.current)) {
      if (!canModifyObject(useStore.getState().objects[id])) continue;
      const nx = s.x + delta.x;
      const ny = s.y + delta.y;
      updateObjectLocal(id, { x: nx, y: ny });
      // todos los miembros del grupo streamean su posición (throttled por id):
      // los demás clientes ven el grupo moverse en vivo, no solo al soltar
      sendThrottled(`drag-${id}`, "token.move", { id, x: nx, y: ny });
    }
  };

  const onDragEnd = (e: Konva.KonvaEventObject<DragEvent>) => {
    if (!isCurrentScene(revision)) return;
    const grid = gridFromConfig(gridConfig);
    let pos = e.target.position();
    if (gridConfig.snap) pos = grid.snap(pos);
    const start = groupStart.current[obj.id] ?? pos;
    const delta = { x: pos.x - start.x, y: pos.y - start.y };
    const ids = Object.keys(groupStart.current);
    for (const [id, s] of Object.entries(groupStart.current)) {
      if (!canModifyObject(useStore.getState().objects[id])) continue;
      const nx = s.x + delta.x;
      const ny = s.y + delta.y;
      updateObjectLocal(id, { x: nx, y: ny });
      // posición final garantizada al soltar
      wsClient.send("token.move", { id, x: nx, y: ny });
    }
    if (ids.length === 0 && canModifyObject(obj)) {
      updateObjectLocal(obj.id, { x: pos.x, y: pos.y });
      wsClient.send("token.move", { id: obj.id, x: pos.x, y: pos.y });
    }
    groupStart.current = {};
  };

  const badges: { emoji: string; color: string; label: string }[] = d.badges ?? [];

  return (
    <Group
      id={obj.id}
      name="scene-object"
      x={d.x ?? 0}
      y={d.y ?? 0}
      rotation={d.rotation ?? 0}
      scaleX={d.scaleX ?? 1}
      scaleY={d.scaleY ?? 1}
      draggable={draggable}
      onClick={onClick}
      onDragStart={onDragStart}
      onDragMove={onDragMove}
      onDragEnd={onDragEnd}
      ref={(node) => registerNode(obj.id, node)}
    >
      {img ? (
        <KImage
          image={img}
          width={sizePx}
          height={sizePx}
          offsetX={sizePx / 2}
          offsetY={sizePx / 2}
          cornerRadius={sizePx / 8}
        />
      ) : (
        <Rect
          width={sizePx}
          height={sizePx}
          offsetX={sizePx / 2}
          offsetY={sizePx / 2}
          fill="#555"
          cornerRadius={sizePx / 8}
        />
      )}
      {selected && (
        <Rect
          width={sizePx + 8}
          height={sizePx + 8}
          offsetX={sizePx / 2 + 4}
          offsetY={sizePx / 2 + 4}
          stroke="#4fc3f7"
          strokeWidth={2}
          dash={[6, 4]}
          listening={false}
        />
      )}
      {d.show_name !== false && d.name && (
        <Text
          text={d.name}
          fontSize={14}
          fill="#fff"
          x={-sizePx / 2}
          y={sizePx / 2 + 2}
          width={sizePx}
          align="center"
          listening={false}
          shadowColor="#000"
          shadowBlur={3}
        />
      )}
      {health && (health.visible || role === "dm") && (
        <Group rotation={-(d.rotation ?? 0)}>
          <Group
            x={-barWidth / 2} y={-sizePx / 2 - 18}
            onPointerDown={stopHealthPress}
            onMouseDown={stopHealthPress}
            onTouchStart={stopHealthPress}
            onClick={openHealthEditor}
            onTap={openHealthEditor}
          >
            <Rect width={barWidth} height={14} cornerRadius={3} fill="#1a1e25" />
            <Rect x={1} y={1} width={(barWidth - 2) * healthRatio} height={12} cornerRadius={2}
              fill={healthColor} listening={false} />
            <Rect
              width={barWidth} height={14} cornerRadius={3}
              stroke={health.visible ? "#c5cbd4" : "#c5a3ff"} strokeWidth={1}
              dash={health.visible ? undefined : [3, 2]}
              listening={false}
            />
            <Text width={barWidth} height={14} text={`${health.current}/${health.max}`}
              fill="#fff" fontSize={11} align="center" verticalAlign="middle" listening={false} />
          </Group>
        </Group>
      )}
      {badges.map((b, i) => (
        <Text
          key={`${b.emoji}-${i}`}
          text={b.emoji}
          fontSize={18}
          x={sizePx / 2 - 20}
          y={-sizePx / 2 + i * 20}
          listening={false}
        />
      ))}
    </Group>
  );
}
