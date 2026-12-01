import { useState } from "react";
import { Group, Label, Tag, Text } from "react-konva";
import type { BackgroundTransform } from "../grid";
import { hasPermission, useStore } from "../store";
import { wsClient } from "../ws";
import { getNode, registerNode } from "./nodeRegistry";

export function SceneLinkList() {
  const edit = useStore((s) => hasPermission(s, "maps"));
  const disabled = useStore((s) => !!s.scenePending || !s.snapshotReceived);
  const scenes = useStore((s) => s.scenes);
  const sceneId = useStore((s) => s.sceneId);
  const links = useStore((s) => s.sceneLinks);
  const placing = useStore((s) => s.placingLinkTo);
  const [chosen, setChosen] = useState("");
  const destinations = scenes.filter((s) => s.id !== sceneId);
  const marked = destinations.filter((s) => links[s.id]);
  const available = destinations.filter((s) => !links[s.id]);
  const nextId = available.find((s) => s.id === chosen)?.id ?? available[0]?.id;
  const place = (id: string) => {
    useStore.getState().setTool("select");
    useStore.setState({ placingLinkTo: id });
  };
  if (!destinations.length || (!edit && !marked.length)) return null;

  return (
    <section className="scene-links" aria-label="Marcadores de escena">
      <div className="library-section">Marcadores de escena</div>
      {marked.map((s) => (
        <div className="scene-link-row" key={s.id}>
          <button className="mini scene-link-name" disabled={disabled} title={`Abrir ${s.name} en tu tablero`}
            onClick={() => wsClient.navigate("view", s.id)}>{s.name}</button>
          {edit && (
            <>
              <button className="mini" aria-label={`Mover marcador de ${s.name}`} title="Mover marcador" onClick={() => place(s.id)}>✥</button>
              <button className="mini" aria-label={`Quitar marcador de ${s.name}`} title="Quitar marcador" onClick={() => {
                if (placing === s.id) useStore.setState({ placingLinkTo: null });
                wsClient.send("scene.removeLink", { sceneId, targetId: s.id });
              }}>✕</button>
            </>
          )}
        </div>
      ))}
      {edit && (placing ? (
        <p className="muted small" role="status">
          Hacé clic en el mapa para ubicar {scenes.find((s) => s.id === placing)?.name}.{" "}
          <button className="mini" onClick={() => useStore.setState({ placingLinkTo: null })}>Cancelar</button>
        </p>
      ) : nextId && (
        <div className="scene-link-row">
          <select aria-label="Escena de destino" value={nextId} onChange={(e) => setChosen(e.target.value)}>
            {available.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </select>
          <button className="mini" onClick={() => place(nextId)}>Colocar</button>
        </div>
      ))}
    </section>
  );
}

export function SceneLinkPins({ transform }: { transform: BackgroundTransform }) {
  const links = useStore((s) => s.sceneLinks);
  const scenes = useStore((s) => s.scenes);
  const cameraScale = useStore((s) => s.camera.scale);
  const enabled = useStore((s) => s.tool === "select" && !s.backgroundUnlocked && !s.scenePending);
  const iconScale = 1 / (cameraScale * transform.scale);
  return (
    <Group ref={(node) => registerNode("scene-map", node)}
      x={transform.x} y={transform.y} rotation={transform.rotation}
      scaleX={transform.scale} scaleY={transform.scale} listening={enabled}>
      {scenes.filter((s) => links[s.id]).map((s) => (
        <Label key={s.id} x={links[s.id].x} y={links[s.id].y}
          scaleX={iconScale} scaleY={iconScale} rotation={-transform.rotation}
          onClick={(e) => { if (e.evt.button === 0) wsClient.navigate("view", s.id); }}
          onTap={() => wsClient.navigate("view", s.id)}>
          <Tag fill="#243955" stroke="#a7d8ff" strokeWidth={1} cornerRadius={4}
            pointerDirection="down" pointerWidth={9} pointerHeight={7} />
          <Text text={s.name.length > 26 ? s.name.slice(0, 25) + "…" : s.name}
            padding={5} fontSize={13} fill="#fff" />
        </Label>
      ))}
    </Group>
  );
}

export function SceneLinkPlacement() {
  const targetId = useStore((s) => hasPermission(s, "maps") && s.placingLinkTo);
  const sceneId = useStore((s) => s.sceneId);
  if (!targetId) return null;
  return (
    <button className="scene-link-placement" aria-label="Colocar marcador en el mapa"
      onClick={(e) => {
        const map = getNode("scene-map");
        if (!map) return;
        const rect = e.currentTarget.getBoundingClientRect();
        const point = map.getAbsoluteTransform().copy().invert().point({
          x: e.detail ? e.clientX - rect.left : rect.width / 2,
          y: e.detail ? e.clientY - rect.top : rect.height / 2,
        });
        wsClient.send("scene.setLink", { sceneId, targetId, ...point });
        useStore.setState({ placingLinkTo: null });
      }} />
  );
}
