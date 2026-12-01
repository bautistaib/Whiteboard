import { hasPermission, useStore, type SceneSummary } from "../store";
import { wsClient } from "../ws";

export default function SceneTabs() {
  const scenes = useStore((s) => s.scenes);
  const manage = useStore((s) => hasPermission(s, "scenes"));
  const canGather = useStore((s) => hasPermission(s, "navigate"));
  const sceneId = useStore((s) => s.sceneId);
  const pending = useStore((s) => s.scenePending);
  const connected = useStore((s) => s.snapshotReceived);
  const disabled = !connected || !!pending;

  const createScene = () => {
    const suggested = `Escena ${scenes.length + 1}`;
    const name = window.prompt("Nombre de la escena:", suggested);
    if (name !== null) wsClient.send("scene.create", { id: crypto.randomUUID(), name: name.trim() || suggested });
  };

  const renameScene = (scene: SceneSummary) => {
    const name = window.prompt("Nombre de la escena:", scene.name)?.trim();
    if (name) wsClient.send("scene.rename", { sceneId: scene.id, name });
  };

  const deleteScene = (scene: SceneSummary) => {
    if (window.confirm(`¿Borrar la escena «${scene.name}» con todo su contenido?`)) {
      wsClient.send("scene.delete", { sceneId: scene.id });
    }
  };

  return (
    <>
      <span className="scene-tabs" role="group" aria-label="Escenas">
        {scenes.map((s) => (
          <span className="scene-tab-item" key={s.id}>
            <button
              className={`scene-tab ${s.id === sceneId ? "active" : ""}`}
              aria-current={s.id === sceneId ? "page" : undefined}
              disabled={disabled}
              onClick={() => wsClient.navigate("view", s.id)}
              onDoubleClick={manage ? () => renameScene(s) : undefined}
              title={[s.id === sceneId ? "Tu escena actual" : "Abrir en tu tablero",
                manage && "Doble clic para renombrar"].filter(Boolean).join(" · ")}
            >
              {s.name}
            </button>
            {manage && !s.isActive && scenes.length > 1 && (
              <button className="scene-del" disabled={disabled} aria-label={`Borrar ${s.name}`}
                title="Borrar esta escena (con todo su contenido)" onClick={() => deleteScene(s)}>
                ✕
              </button>
            )}
          </span>
        ))}
        {manage && (
          <button className="scene-tab add" disabled={disabled} title="Nueva escena" onClick={createScene}>+</button>
        )}
      </span>
      {canGather && (
        <button className="mini scene-gather" disabled={disabled} title="Llevar a la mesa a tu escena actual"
          onClick={() => wsClient.navigate("gather", sceneId)}>
          {pending?.action === "gather" ? "Reuniendo…" : "Reunir a todos aquí"}
        </button>
      )}
    </>
  );
}
