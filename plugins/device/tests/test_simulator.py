"""Focused tests for disposable device state."""

from concurrent.futures import ThreadPoolExecutor
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

DEVICE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEVICE))
import simulator  # noqa: E402


class SimulatorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()

    def test_scenarios_and_isolation(self) -> None:
        expected = {
            "healthy": ("running", True),
            "failed": ("failed", True),
            "probe-down": ("failed", False),
        }
        self.assertEqual(set(simulator.SCENARIOS), set(expected))
        for scenario, (service, probe) in expected.items():
            path = self.root / scenario
            simulator.create(path, scenario)
            self.assertEqual(
                simulator.read_state(path),
                {
                    "device_id": "device-001",
                    "service_state": service,
                    "probe_available": probe,
                    "restart_count": 0,
                },
            )
        simulator.restore_probe(self.root / "probe-down")
        self.assertTrue(
            simulator.read_state(self.root / "probe-down")["probe_available"]
        )
        self.assertFalse(
            simulator.read_state(self.root / "failed")["service_state"] == "running"
        )

    def test_restore_is_idempotent_and_preserves_state(self) -> None:
        path = self.root / "device"
        simulator.create(path, "probe-down")
        before = simulator.read_state(path)
        simulator.restore_probe(path)
        simulator.restore_probe(path)
        before["probe_available"] = True
        self.assertEqual(simulator.read_state(path), before)

    def test_concurrent_restarts_change_only_once(self) -> None:
        path = self.root / "device"
        simulator.create(path, "probe-down")
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(simulator.restart_service, (path, path)))
        self.assertEqual(sorted(result["changed"] for result in results), [False, True])
        self.assertTrue(all(result["restart_count"] == 1 for result in results))
        self.assertEqual(
            simulator.read_state(path),
            {
                "device_id": "device-001",
                "service_state": "running",
                "probe_available": False,
                "restart_count": 1,
            },
        )

    def test_restart_overflow_preserves_state(self) -> None:
        path = self.root / "device"
        simulator.create(path, "failed")
        with sqlite3.connect(path / simulator.DATABASE) as connection:
            connection.execute("UPDATE device SET restart_count = ?", (2**63 - 1,))
        before = simulator.read_state(path)
        with self.assertRaises(OverflowError):
            simulator.restart_service(path)
        self.assertEqual(simulator.read_state(path), before)

    def test_repeated_setup_and_unknown_scenario(self) -> None:
        path = self.root / "device"
        simulator.create(path, "failed")
        with self.assertRaises(FileExistsError):
            simulator.create(path, "healthy")
        self.assertEqual(simulator.read_state(path)["service_state"], "failed")
        with self.assertRaises(ValueError):
            simulator.create(self.root / "unknown", "unknown")
        self.assertFalse((self.root / "unknown").exists())

    def test_missing_database_and_invalid_paths_do_not_create_database(self) -> None:
        path = self.root / "empty"
        path.mkdir()
        for candidate in (path, self.root / "missing"):
            for operation in (
                simulator.read_state,
                simulator.restore_probe,
                simulator.restart_service,
            ):
                with self.assertRaises(ValueError):
                    operation(candidate)
        self.assertFalse((path / simulator.DATABASE).exists())
        file_path = self.root / "file"
        file_path.touch()
        with self.assertRaises(ValueError):
            simulator.read_state(file_path)

    def test_failed_setup_removes_only_new_fixture(self) -> None:
        existing = self.root / "existing"
        existing.mkdir()
        marker = existing / "keep"
        marker.write_text("untouched")
        with self.assertRaises(FileExistsError):
            simulator.create(existing, "healthy")
        self.assertEqual(marker.read_text(), "untouched")

        original = simulator._initialize

        def fail_after_initialization(
            database: Path, service: str, probe: bool
        ) -> None:
            original(database, service, probe)
            raise OSError("injected setup failure")

        path = self.root / "partial"
        with mock.patch.object(simulator, "_initialize", fail_after_initialization):
            with self.assertRaisesRegex(OSError, "injected setup failure"):
                simulator.create(path, "failed")
        self.assertFalse(path.exists())
        self.assertEqual(marker.read_text(), "untouched")

    def test_symlinks_are_rejected(self) -> None:
        path = self.root / "device"
        simulator.create(path, "healthy")
        link = self.root / "link"
        link.symlink_to(path, target_is_directory=True)
        for operation in (simulator.read_state, simulator.restore_probe):
            with self.assertRaises(ValueError):
                operation(link)
        with self.assertRaises(ValueError):
            simulator.create(link / "new", "healthy")
        database = path / simulator.DATABASE
        database.rename(path / "real.sqlite3")
        database.symlink_to(path / "real.sqlite3")
        with self.assertRaises(ValueError):
            simulator.read_state(path)

    def test_parent_traversal_is_rejected_before_path_normalization(self) -> None:
        path = self.root / "device"
        simulator.create(path, "probe-down")
        link = self.root / "link"
        link.symlink_to(path, target_is_directory=True)
        ambiguous = link / ".." / "device"
        for operation in (simulator.read_state, simulator.restore_probe):
            with self.assertRaises(ValueError):
                operation(ambiguous)
        with self.assertRaises(ValueError):
            simulator.create(link / ".." / "new", "healthy")
        self.assertFalse(simulator.read_state(path)["probe_available"])

    def test_invalid_schema_and_state_are_rejected(self) -> None:
        for name, statement in (
            ("version", "PRAGMA user_version = 2"),
            ("device", "UPDATE device SET device_id = 'other'"),
            ("service", "UPDATE device SET service_state = 'unknown'"),
            ("probe", "UPDATE device SET probe_available = 2"),
            ("count", "UPDATE device SET restart_count = -1"),
            ("empty", "DELETE FROM device"),
            ("schema", "ALTER TABLE device ADD COLUMN extra TEXT"),
            ("table", "CREATE TABLE extra (value TEXT)"),
            ("view", "CREATE VIEW extra AS SELECT * FROM device"),
            ("index", "CREATE INDEX extra ON device(service_state)"),
            (
                "trigger",
                "CREATE TRIGGER extra AFTER UPDATE ON device BEGIN "
                "UPDATE device SET restart_count = restart_count + 1; END",
            ),
        ):
            path = self.root / name
            simulator.create(path, "failed")
            with sqlite3.connect(path / simulator.DATABASE) as connection:
                connection.execute(statement)
                before = connection.execute("SELECT * FROM device").fetchall()
            for operation in (simulator.read_state, simulator.restore_probe):
                with self.subTest(name=name, operation=operation.__name__):
                    with self.assertRaises(ValueError):
                        operation(path)
            with sqlite3.connect(path / simulator.DATABASE) as connection:
                self.assertEqual(
                    connection.execute("SELECT * FROM device").fetchall(), before
                )

    def test_cli_create_restore_and_errors(self) -> None:
        path = self.root / "cli"
        command = [sys.executable, "-B", str(DEVICE / "demo.py")]
        for args in (["create", str(path), "probe-down"], ["restore-probe", str(path)]):
            result = subprocess.run(command + args, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(simulator.read_state(path)["probe_available"])
        result = subprocess.run(
            command + ["create", str(path), "healthy"], capture_output=True, text=True
        )
        self.assertNotEqual(result.returncode, 0)


if __name__ == "__main__":
    unittest.main()
