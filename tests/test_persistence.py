"""Headless unit tests for ``desklet_pet.features.persistence`` (pure stdlib)."""

import os
import tempfile
import unittest

from desklet_pet.features.persistence import FeatureStore


class TestFeatureStore(unittest.TestCase):
    def _store(self, tmp, name="state.json", **kwargs):
        return FeatureStore(os.path.join(tmp, name), **kwargs)

    def test_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "state.json")
            store = self._store(tmp, default={"next_due": {}}, schema_version=1)
            store.save({"next_due": {"water": 123456789.0, "eyes": 987654321.0}})

            # A fresh store object reading the same file gets the data back.
            loaded = self._store(tmp, default={"next_due": {}}, schema_version=1).load()
            self.assertEqual(
                loaded,
                {
                    "schema_version": 1,
                    "next_due": {"water": 123456789.0, "eyes": 987654321.0},
                },
            )
            # Atomic write leaves no temp file behind.
            self.assertEqual(os.listdir(tmp), ["state.json"])

    def test_missing_file_uses_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = self._store(tmp, default={"next_due": {}}, schema_version=1)
            self.assertEqual(store.load(), {"next_due": {}})

    def test_corrupt_json_uses_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "state.json")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("{ not valid json")
            store = self._store(tmp, default={"next_due": {}}, schema_version=1)
            self.assertEqual(store.load(), {"next_due": {}})

    def test_schema_version_mismatch_uses_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "state.json")
            store = self._store(tmp, default={"next_due": {}}, schema_version=1)
            store.save({"next_due": {"water": 1.0}})
            # Bump the expected schema: the file must be treated as stale.
            migrated = self._store(tmp, default={"next_due": {}}, schema_version=2)
            self.assertEqual(migrated.load(), {"next_due": {}})


if __name__ == "__main__":
    unittest.main()
