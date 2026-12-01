#!/usr/bin/env python3

import importlib.util
import json
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch


SCRIPT = (
    Path(__file__).resolve().parent.parent
    / "verify-active-release.py"
)

SPEC = importlib.util.spec_from_file_location(
    "verify_active_release", SCRIPT
)

MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class ActiveReleaseTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)
        self.app = self.root / "application"
        self.web = self.root / "frontend"
        self.source = self.root / "authoritative"

        self.commit = "a" * 40
        self.name = self.commit + "-build-10"

        self.release = self.app / "releases" / self.name
        self.frontend = self.web / "releases" / self.name
        self.state_dir = self.app / "deployment-state"

        for directory in (
            self.release,
            self.frontend,
            self.state_dir,
            self.source
        ):
            directory.mkdir(parents=True)

        self.jar = self.app / "app.jar"
        self.jar.write_bytes(b"backend")

        self.manifest = self.release / "manifest.json"
        self.manifest.write_text("{}")

        self.archive = self.release / "frontend.tar.gz"
        self.archive.write_bytes(b"frontend archive")

        (self.source / "frontend.tar.gz").write_bytes(
            self.archive.read_bytes()
        )

        self.index = self.frontend / "index.html"
        self.index.write_text("Banking application")

        self.inventory = (
            self.frontend / ".release-inventory.json"
        )

        self.inventory.write_text(json.dumps({
            "index.html": MODULE.state.digest(self.index)
        }))

        self.active = self.web / "current"
        self.active.symlink_to(self.frontend)

        self.identity = {
            "git_commit": self.commit,
            "build_number": 10,
            "backend_sha256": MODULE.state.digest(self.jar),
            "frontend_sha256": MODULE.state.digest(self.archive),
            "manifest_sha256": MODULE.state.digest(self.manifest)
        }

        self.current = {
            "commit": self.commit,
            "build_number": "10",
            "sha256": self.identity["backend_sha256"],
            "frontend": {
                "directory": str(self.frontend),
                "sha256": self.identity["frontend_sha256"],
                "inventory_sha256": MODULE.state.digest(
                    self.inventory
                )
            }
        }

        self.save_state()

        self.original_inventory = self.inventory.read_bytes()

    def save_state(self):
        (self.state_dir / "state.json").write_text(
            json.dumps({"current": self.current})
        )

    def mock_extract(self, command, **kwargs):
        destination = Path(
            command[command.index("--destination") + 1]
        )
        destination.mkdir()
        (destination / ".release-inventory.json").write_bytes(
            self.original_inventory
        )

    def verify(self):
        with patch.object(
            MODULE.subprocess,
            "run",
            side_effect=self.mock_extract
        ):
            return MODULE.verify_active(
                self.identity,
                self.source,
                self.app,
                self.web
            )

    def test_valid_release(self):
        result = self.verify()
        self.assertTrue(result["active_backend_verified"])
        self.assertTrue(result["active_frontend_verified"])

    def test_wrong_commit(self):
        self.current["commit"] = "b" * 40
        self.save_state()
        with self.assertRaises(ValueError):
            self.verify()

    def test_wrong_build(self):
        self.current["build_number"] = "11"
        self.save_state()
        with self.assertRaises(ValueError):
            self.verify()

    def test_modified_backend(self):
        self.jar.write_bytes(b"modified")
        with self.assertRaises(ValueError):
            self.verify()

    def test_modified_manifest(self):
        self.manifest.write_text('{"modified": true}')
        with self.assertRaises(ValueError):
            self.verify()

    def test_modified_archive(self):
        self.archive.write_bytes(b"modified archive")
        with self.assertRaises(ValueError):
            self.verify()

    def test_modified_frontend(self):
        self.index.write_text("Modified application")
        with self.assertRaises(ValueError):
            self.verify()

    def test_pending_deployment(self):
        (self.state_dir / "pending-deployment.json").touch()
        with self.assertRaises(ValueError):
            self.verify()

    def test_wrong_frontend_symlink(self):
        self.active.unlink()
        self.active.symlink_to(self.root)
        with self.assertRaises(ValueError):
            self.verify()

    def test_missing_frontend_metadata(self):
        del self.current["frontend"]
        self.save_state()
        with self.assertRaises(ValueError):
            self.verify()

    def test_unexpected_frontend_file(self):
        (self.frontend / "unexpected.js").touch()
        with self.assertRaises(ValueError):
            self.verify()

    def test_coordinated_inventory_tampering(self):
        self.index.write_text("Modified application")

        self.inventory.write_text(json.dumps({
            "index.html": MODULE.state.digest(self.index)
        }))

        self.current["frontend"]["inventory_sha256"] = (
            MODULE.state.digest(self.inventory)
        )

        self.save_state()

        with self.assertRaises(ValueError):
            self.verify()


if __name__ == "__main__":
    unittest.main(verbosity=2)
