import type Konva from "konva";
import { useEffect, useRef } from "react";
import { Image as KImage, Layer, Transformer } from "react-konva";
import { defaultBackgroundTransform } from "../grid";
import { hasPermission, isCurrentScene, useStore } from "../store";
import { wsClient } from "../ws";
import { useAssetImage } from "./useImage";
import { SceneLinkPins } from "./SceneLinks";

/**
 * Capa de fondo: imagen del mapa. Por defecto no seleccionable (locked);
 * el DM puede desbloquearla para mover/rotar/redimensionar. El transform
 * persiste en la config de grilla de la escena.
 */
export default function BackgroundLayer() {
  const backgroundAssetId = useStore((s) => s.backgroundAssetId);
  const assets = useStore((s) => s.library.assets);
  const unlocked = useStore((s) => s.backgroundUnlocked && hasPermission(s, "maps"));
  const sceneId = useStore((s) => s.sceneId);
  const revision = useStore((s) => s.sceneRevision);
  const grid = useStore((s) => s.grid);
  const asset = assets.find((a) => a.id === backgroundAssetId);
  const img = useAssetImage(asset?.filename);

  const imageRef = useRef<Konva.Image>(null);
  const trRef = useRef<Konva.Transformer>(null);

  const tf = grid.backgroundTransform ?? defaultBackgroundTransform();

  useEffect(() => {
    if (unlocked && imageRef.current && trRef.current) {
      trRef.current.nodes([imageRef.current]);
      trRef.current.getLayer()?.batchDraw();
    }
  }, [unlocked, img]);

  const commitTransform = () => {
    const node = imageRef.current;
    if (!node || !isCurrentScene(revision) || !hasPermission(useStore.getState(), "maps")) return;
    const next = {
      x: node.x(),
      y: node.y(),
      scale: node.scaleX(),
      rotation: node.rotation(),
    };
    // reset visual: aplicamos el transform via props (grid), no via node escalado
    wsClient.send("scene.setGrid", { sceneId, patch: { backgroundTransform: next } });
  };

  return (
    <Layer>
      {img && <KImage
        ref={imageRef}
        name="background"
        image={img}
        x={tf.x}
        y={tf.y}
        scaleX={tf.scale}
        scaleY={tf.scale}
        rotation={tf.rotation}
        opacity={tf.opacity}
        listening={unlocked}
        draggable={unlocked}
        onTransformEnd={commitTransform}
        onDragEnd={commitTransform}
      />}
      {unlocked && img && (
        <Transformer
          ref={trRef}
          rotateEnabled={true}
          flipEnabled={false}
          enabledAnchors={[
            "top-left",
            "top-right",
            "bottom-left",
            "bottom-right",
          ]}
          boundBoxFunc={(_old, neo) => {
            // evitar scale 0 o negativo
            if (neo.width < 10 || neo.height < 10) return _old;
            return neo;
          }}
        />
      )}
      <SceneLinkPins transform={backgroundAssetId ? tf : defaultBackgroundTransform()} />
    </Layer>
  );
}
