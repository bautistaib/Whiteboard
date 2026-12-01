import { hasPermission, useStore } from "../store";
import { wsClient } from "../ws";
import { openScene } from "./SceneLinks";

/** Pestañas de escenas: el DM cambia/crea/renombra; todos siguen la activa. */
export default function SceneTabs() {
  const scenes = useStore((s) => s.scenes);
  const manage = useStore((s) => hasPermission(s, "scenes"));
  const navigate = useStore((s) => hasPermission(s, "navigate"));
  const sceneName = useStore((s) => s.sceneName);

  if (!manage && !navigate) {
    return <span className="scene-tabs player">{sceneName}</span>;
  }

  return (
    <span className="scene-tabs">
      {scenes.map((s) => (
        <button
          key={s.id}
          className={`scene-tab ${s.isActive ? "active" : ""}`}
          onClick={() => openScene(s.id)}
          onDoubleClick={() => {
            if (!manage) return;
            const name = window.prompt("Nombre de la escena:", s.name);
            if (name?.trim()) wsClient.send("scene.rename", { sceneId: s.id, name: name.trim() });
          }}
          title={[s.isActive ? "Escena activa" : navigate ? "Cambiar a esta escena" : s.name,
            manage && "Doble clic para renombrar"].filter(Boolean).join(" · ")}
        >
          {s.name}
          {manage && !s.isActive && scenes.length > 1 && (
            <span
              className="scene-del"
              title="Borrar esta escena (con todo su contenido)"
              onClick={(e) => {
                e.stopPropagation();
                if (window.confirm(`¿Borrar la escena "${s.name}" con todo su contenido?`)) {
                  wsClient.send("scene.delete", { sceneId: s.id });
                }
              }}
            >
              ✕
            </span>
          )}
        </button>
      ))}
      {manage && <button
        className="scene-tab add"
        title="Nueva escena"
        onClick={() => {
          const name = window.prompt("Nombre de la escena:", `Escena ${scenes.length + 1}`);
          if (name === null) return;
          wsClient.send("scene.create", {
            id: crypto.randomUUID(),
            name: name?.trim() || `Escena ${scenes.length + 1}`,
          });
        }}
      >
        +
      </button>}
    </span>
  );
}
