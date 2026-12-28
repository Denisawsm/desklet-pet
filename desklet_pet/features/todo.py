"""Todo list (M5): pure stdlib, wall-clock epoch ms.

Add, toggle/check, delete and list todo items with an optional due-today
date tag, persisted atomically via :class:`desklet_pet.features.persistence.FeatureStore`.

Completing a task emits a trigger: :meth:`toggle` returns ``True`` when an
item transitions to done, and the shell reacts with ``behavior.on_pet(...)``
(a non-forced ``happy`` reaction that is ignored while ``sleep_forced``).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from desklet_pet.features.persistence import FeatureStore

logger = logging.getLogger(__name__)


@dataclass
class TodoItem:
    id: int
    text: str
    done: bool
    due: str | None  # optional due-today date tag, "YYYY-MM-DD"
    created_ms: float


class TodoStore:
    """In-memory todo list backed by an atomic JSON feature store."""

    def __init__(self, store: FeatureStore) -> None:
        self._store = store
        self._items: dict[int, TodoItem] = {}
        self._next_id = 1
        self._load()

    # ------------------------------------------------------------------ info
    def list(self) -> list[TodoItem]:
        """All items, oldest first."""
        return [self._items[key] for key in sorted(self._items)]

    def find(self, item_id: int) -> TodoItem | None:
        return self._items.get(int(item_id))

    # ------------------------------------------------------------------ API
    def add(self, text: str, due: str | None = None, now_ms: float = 0.0) -> TodoItem:
        """Add *text* (optionally due on *due*) and return the new item."""
        item = TodoItem(
            id=self._next_id,
            text=str(text).strip(),
            done=False,
            due=due,
            created_ms=float(now_ms),
        )
        self._items[item.id] = item
        self._next_id += 1
        self.save()
        return item

    def toggle(self, item_id: int, now_ms: float = 0.0) -> bool | None:
        """Toggle *item_id*; return the new ``done`` state, or ``None`` if unknown.

        Returns ``True`` exactly when the item transitions to done -- the
        signal for the shell to play a ``happy`` reaction.
        """
        item = self._items.get(int(item_id))
        if item is None:
            return None
        item.done = not item.done
        self.save()
        return item.done

    def delete(self, item_id: int) -> bool:
        """Delete *item_id*; return ``False`` if unknown."""
        if int(item_id) not in self._items:
            return False
        del self._items[int(item_id)]
        self.save()
        return True

    def save(self) -> None:
        self._store.save(self.state())

    # --------------------------------------------------------------- persistence
    def state(self) -> dict[str, object]:
        return {
            "items": [
                {
                    "id": item.id,
                    "text": item.text,
                    "done": item.done,
                    "due": item.due,
                    "created_ms": item.created_ms,
                }
                for item in self._items.values()
            ],
            "next_id": self._next_id,
        }

    def _load(self) -> None:
        data = self._store.load()
        if not isinstance(data, dict):
            return
        raw_items = data.get("items")
        if isinstance(raw_items, list):
            for raw in raw_items:
                try:
                    item = TodoItem(
                        id=int(raw["id"]),
                        text=str(raw.get("text", "")),
                        done=bool(raw.get("done", False)),
                        due=raw.get("due"),
                        created_ms=float(raw.get("created_ms", 0.0)),
                    )
                except (KeyError, TypeError, ValueError) as exc:
                    logger.warning("Todo: skipping invalid item %r (%s)", raw, exc)
                    continue
                self._items[item.id] = item
                if item.id >= self._next_id:
                    self._next_id = item.id + 1
        try:
            self._next_id = max(self._next_id, int(data.get("next_id", self._next_id)))
        except (TypeError, ValueError):
            pass
