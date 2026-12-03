import { hasPermission, ownsBoardObject, useStore, type Role, type SceneObj } from "./store";

export function canModifyObject(obj: SceneObj | undefined, st = useStore.getState()): boolean {
  return !!obj && (hasPermission(st, "objects") || ownsBoardObject(obj.owner, st) ||
    (obj.type === "token" && st.grid.playersMoveAny));
}

export function useCanModify(obj: SceneObj | undefined): boolean {
  return useStore((st) => canModifyObject(obj, st));
}

export function canEditTokenHealth(obj: SceneObj | undefined, role: Role): boolean {
  return obj?.type === "token" && (role === "dm" || obj.data.health?.visible === true);
}
