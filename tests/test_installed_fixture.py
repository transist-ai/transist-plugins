"""Regression checks for native installed fixture teardown, without a runtime."""

import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from installed_fixture import loopback_peer, remove_disposable_directory, settle_runs


class FixtureTeardownTests(unittest.TestCase):
    """Planned states are active; cleanup must finish before fixture removal."""

    def test_linux_peer_proof(self) -> None:
        """Only denial-only cases can omit a private peer binding."""
        with tempfile.TemporaryDirectory() as root, patch(
            "namespace_peers.load_file"
        ) as load, patch("installed_fixture.sys.platform", "linux"):
            peer = MagicMock(server_port=8123)
            workspace = Path(root)
            transport = (
                load.return_value.NamespacePeers.return_value.__enter__.return_value
            )
            transport.events = []
            with loopback_peer(peer, workspace, workspace / "home", expect_call=False):
                pass
            for namespace, ports in ((1, [8123]), (2, [9999])):
                transport.events = [
                    dict(event="bound", host_netns=1, netns=namespace, ports=ports)
                ]
                with self.assertRaisesRegex(AssertionError, "private namespace"):
                    with loopback_peer(peer, workspace, workspace / "home"):
                        pass
            transport.events = [
                dict(event="bound", host_netns=1, netns=2, ports=[8123])
            ]
            with loopback_peer(peer, workspace, workspace / "home"):
                pass

    def test_disappearing_child_retries_until_root_is_removed(self) -> None:
        """A concurrent summary rename cannot leave a fixture behind or fail cleanup."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "fixture"
            root.mkdir()
            child = root / "summary.tmp"
            child.write_text("fixture")
            real_remove = shutil.rmtree
            calls = []

            def remove(path: Path) -> None:
                """Simulate a disappearing child, then actually remove the root."""
                calls.append(path)
                if len(calls) == 1:
                    child.unlink()
                    raise FileNotFoundError(str(child))
                real_remove(path)

            with patch("installed_fixture.shutil.rmtree", side_effect=remove):
                remove_disposable_directory(root)
            self.assertEqual(calls, [root, root])
            self.assertFalse(root.exists())

    def test_fixture_permission_errors_are_not_suppressed(self) -> None:
        """Only transient rename/flush races qualify for a bounded retry."""
        with patch(
            "installed_fixture.shutil.rmtree", side_effect=PermissionError("denied")
        ):
            with self.assertRaises(PermissionError):
                remove_disposable_directory(Path("unused-fixture"))

    def test_planned_cancels_then_waits_for_cleanup(self) -> None:
        """Poll planned/running through cancellation and asynchronous cleanup."""
        with tempfile.TemporaryDirectory() as root:
            home = Path(root)
            (home / "runs/run_fixture").mkdir(parents=True)
            reports = iter(
                [
                    {"status": "planned"},
                    {"status": "running"},
                    {"status": "canceled"},
                    {"status": "canceled", "cleanup": {}},
                    {"status": "canceled", "cleanup": {"finished_at_ms": 1}},
                ]
            )
            calls = []

            def cli(*args: str) -> str:
                """Record commands and simulate a detached runtime's transitions."""
                calls.append(args)
                return json.dumps(next(reports)) if args[1] == "show" else "{}"

            with patch("installed_fixture.time.sleep"):
                settle_runs(home, cli)
            self.assertEqual(calls[1], ("runs", "cancel", "fixture"))
            self.assertEqual(calls[4], ("runs", "cleanup", "fixture"))
            self.assertEqual(calls[-1], ("runs", "show", "fixture"))

    def test_cleanup_retries_only_finishing_owner(self) -> None:
        """Retry the short terminal ownership race, never a policy error."""
        with tempfile.TemporaryDirectory() as root:
            home = Path(root)
            (home / "runs/run_fixture").mkdir(parents=True)
            attempts = []

            def cli(*args: str) -> str:
                """Return a terminal state while the runner still owns its tree."""
                if args[1] == "show":
                    return '{"status":"failed"}'
                attempts.append(args)
                if len(attempts) == 1:
                    raise AssertionError(
                        "cannot start cleanup for 'fixture': run tree is still "
                        "owned by an active run process (pid 42) that is finishing"
                    )
                raise AssertionError("policy denied")

            with self.assertRaisesRegex(AssertionError, "policy denied"):
                settle_runs(home, cli)
            self.assertEqual(attempts, [("runs", "cleanup", "fixture")] * 2)

    def test_success_and_finished_cleanup_need_no_mutation(self) -> None:
        """Successful or already-cleaned terminal runs are inspection-only."""
        for report in (
            {"status": "success"},
            {"status": "failed", "cleanup": {"finished_at_ms": 1}},
        ):
            with self.subTest(report=report), tempfile.TemporaryDirectory() as root:
                home = Path(root)
                (home / "runs/run_fixture").mkdir(parents=True)
                calls = []

                def cli(*args: str) -> str:
                    """Return an immutable terminal report and capture any mutation."""
                    calls.append(args)
                    return json.dumps(report)

                settle_runs(home, cli)
                self.assertEqual(calls, [("runs", "show", "fixture")])

    def test_nonterminal_deadline_is_failure(self) -> None:
        """Never turn an uncompleted cancellation into successful teardown."""
        with tempfile.TemporaryDirectory() as root:
            home = Path(root)
            (home / "runs/run_fixture").mkdir(parents=True)
            with patch("installed_fixture.time.monotonic", side_effect=[0, 21]):
                with self.assertRaisesRegex(AssertionError, "cancellation"):
                    settle_runs(home, lambda *args: '{"status":"planned"}')
