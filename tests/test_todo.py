"""Headless unit tests for ``desklet_pet.features.todo`` (pure stdlib)."""

import os
import tempfile
import unittest

from desklet_pet.features.persistence import FeatureStore
from desklet_pet.features.todo import TodoItem, TodoStore


def _make_store(tmp):
    return FeatureStore(
        os.path.join(tmp, "todos.json"),
        default={"items": [], "next_id": 1},
        schema_version=1,
    )


class TestTodo(unittest.TestCase):
    # ------------------------------------------------------------- add / toggle
    def test_add_toggle_delete(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = TodoStore(_make_store(tmp))
            item = store.add("Buy milk", due="2026-12-29", now_ms=1000.0)
            self.assertEqual(item.id, 1)
            self.assertEqual(item.text, "Buy milk")
            self.assertEqual(item.due, "2026-12-29")
            self.assertFalse(item.done)

            # Completing returns True (the "happy reaction" trigger).
            self.assertTrue(store.toggle(1, 2000.0))
            self.assertTrue(store.find(1).done)

            # Toggling again reopens (False).
            self.assertFalse(store.toggle(1, 3000.0))
            self.assertFalse(store.find(1).done)

            # Unknown id is a no-op.
            self.assertIsNone(store.toggle(42, 4000.0))

            self.assertTrue(store.delete(1))
            self.assertIsNone(store.find(1))
            self.assertFalse(store.delete(1))

    def test_ids_do_not_reuse(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = TodoStore(_make_store(tmp))
            store.add("one", now_ms=1.0)
            store.add("two", now_ms=2.0)
            store.delete(1)
            item = store.add("three", now_ms=3.0)
            self.assertEqual(item.id, 3)

    def test_list_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = TodoStore(_make_store(tmp))
            store.add("c", now_ms=3.0)
            store.add("a", now_ms=1.0)
            store.add("b", now_ms=2.0)
            ids = [item.id for item in store.list()]
            self.assertEqual(ids, [1, 2, 3])

    # ------------------------------------------------------------- persistence
    def test_persistence_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "todos.json")
            store = TodoStore(_make_store(tmp))
            store.add("first", due="2026-12-29", now_ms=100.0)
            store.toggle(1, 200.0)

            reloaded = TodoStore(
                FeatureStore(path, default={"items": [], "next_id": 1}, schema_version=1)
            )
            items = reloaded.list()
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0].text, "first")
            self.assertEqual(items[0].due, "2026-12-29")
            self.assertTrue(items[0].done)

    def test_corrupt_json_recovers(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "todos.json")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("{ not valid json")
            store = TodoStore(_make_store(tmp))
            self.assertEqual(store.list(), [])
            item = store.add("after corrupt", now_ms=10.0)
            self.assertEqual(item.id, 1)

    def test_schema_version_mismatch_recovers(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "todos.json")
            store = TodoStore(_make_store(tmp))
            store.add("before", now_ms=10.0)

            migrated = TodoStore(
                FeatureStore(path, default={"items": [], "next_id": 1}, schema_version=2)
            )
            self.assertEqual(migrated.list(), [])


if __name__ == "__main__":
    unittest.main()
