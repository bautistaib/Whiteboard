"""Pilas de undo/redo por usuario (solo memoria, cap 50 — per spec).

Cada entrada identifica la escena y la inversa generada por `ops.compute_inverse`.
Deshacer aplica la inversa como op nueva (broadcasteada); rehacer reaplica.
"""

from __future__ import annotations

from collections import deque
from typing import Any

CAP = 50

Entry = tuple[str | None, dict[str, Any]]


class UserStacks:
    def __init__(self) -> None:
        self.undo: deque[Entry] = deque(maxlen=CAP)
        self.redo: deque[Entry] = deque(maxlen=CAP)

    @staticmethod
    def pop_scene(stack: deque[Entry], scene_id: str | None) -> dict[str, Any] | None:
        for index in range(len(stack) - 1, -1, -1):
            target, inverse = stack[index]
            if target == scene_id:
                del stack[index]
                return inverse
        return None


class UndoManager:
    def __init__(self) -> None:
        self._stacks: dict[tuple[str, str], UserStacks] = {}

    def _for(self, campaign_id: str, client_id: str) -> UserStacks:
        key = (campaign_id, client_id)
        if key not in self._stacks:
            self._stacks[key] = UserStacks()
        return self._stacks[key]

    def push_undo(
        self, campaign_id: str, client_id: str, inverse: dict[str, Any] | None, scene_id: str | None = None
    ) -> None:
        """Registra la inversa e invalida el redo de esa escena."""
        if inverse is None:
            return
        stacks = self._for(campaign_id, client_id)
        stacks.undo.append((scene_id, inverse))
        stacks.redo = deque((entry for entry in stacks.redo if entry[0] != scene_id), maxlen=CAP)

    def push_redo(self, campaign_id: str, client_id: str, inverse: dict[str, Any], scene_id: str | None = None) -> None:
        self._for(campaign_id, client_id).redo.append((scene_id, inverse))

    def push_undo_from_redo(
        self, campaign_id: str, client_id: str, inverse: dict[str, Any], scene_id: str | None = None
    ) -> None:
        """Rehacer vuelve a apilar en undo sin tocar redo."""
        self._for(campaign_id, client_id).undo.append((scene_id, inverse))

    def pop_undo(self, campaign_id: str, client_id: str, scene_id: str | None = None) -> dict[str, Any] | None:
        stacks = self._for(campaign_id, client_id)
        return stacks.pop_scene(stacks.undo, scene_id)

    def pop_redo(self, campaign_id: str, client_id: str, scene_id: str | None = None) -> dict[str, Any] | None:
        stacks = self._for(campaign_id, client_id)
        return stacks.pop_scene(stacks.redo, scene_id)

    def clear_campaign(self, campaign_id: str) -> None:
        """Descarta las pilas de una campaña eliminada."""
        for key in [k for k in self._stacks if k[0] == campaign_id]:
            del self._stacks[key]

    def clear_scene(self, campaign_id: str, scene_id: str) -> None:
        for (campaign, _actor), stacks in self._stacks.items():
            if campaign == campaign_id:
                stacks.undo = deque((entry for entry in stacks.undo if entry[0] != scene_id), maxlen=CAP)
                stacks.redo = deque((entry for entry in stacks.redo if entry[0] != scene_id), maxlen=CAP)


undo_manager = UndoManager()
