import { hasPermission, ownsBoardObject, useStore, type SceneObj } from "./store";

export function canModifyObject(obj: SceneObj | undefined, st = useStore.getState()): boolean {
  return !!obj && (hasPermission(st, "objects") || ownsBoardObject(obj.owner, st) ||
    (obj.type === "token" && st.grid.playersMoveAny));
}

export function useCanModify(obj: SceneObj | undefined): boolean {
  return useStore((st) => canModifyObject(obj, st));
}
