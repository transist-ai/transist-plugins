"""Offline APP contract and network policy regressions."""

import importlib.util
import pathlib
import socket
import sys
import tempfile
import unittest
from unittest import mock
from urllib.parse import urlsplit

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parents[1] / "tests"))
import support  # noqa: E402

SPEC = importlib.util.spec_from_file_location("http_plugin", ROOT / "plugin.py")
PLUGIN = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PLUGIN)


class RuntimeContractTests(unittest.TestCase):
    """Validate envelopes and destination lifetimes without upstream calls."""

    def test_app_frames(self) -> None:
        """Success omits absent optionals and byte progress matches strict APP."""
        request = {"invoke_id": "unit"}
        self.assertEqual(PLUGIN.PLUGIN_VERSION, "0.2.0")
        for frame, name in [
            (PLUGIN.result_frame(request, "success"), "invoke.result"),
            (
                PLUGIN.result_frame(
                    request,
                    "failed",
                    error=PLUGIN.canonical_error("validation_error", "invalid"),
                ),
                "invoke.result",
            ),
            (PLUGIN.progress_frame(request, 65536), "invoke.progress"),
        ]:
            support.contract_validator(f"app/{name}.v1.schema.json").validate(frame)

    def test_dest_containment(self) -> None:
        """Resolve durable/scratch paths in their roots; reject escaping symlinks."""
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory).resolve()
            workspace, scratch = root / "workspace", root / "scratch"
            workspace.mkdir()
            scratch.mkdir()
            request = {
                "paths": {"workspace_dir": str(workspace), "run_root": str(scratch)}
            }
            self.assertEqual(
                PLUGIN.resolve_download_dest(request, "files/a.bin"),
                str(workspace / "files/a.bin"),
            )
            self.assertEqual(
                PLUGIN.resolve_download_dest(request, "run://files/a.bin"),
                str(scratch / "files/a.bin"),
            )
            (workspace / "escape").symlink_to(scratch, target_is_directory=True)
            for dest in [
                "../a",
                "escape/a",
                "repo://a",
                "/a",
                "run://../a",
                "run:///a",
                ".",
                "",
            ]:
                with self.subTest(dest=dest), self.assertRaises(PLUGIN.ValidationError):
                    PLUGIN.resolve_download_dest(request, dest)


class LoopbackTests(unittest.TestCase):
    """Keep local requests pinned to reviewed endpoints without external traffic."""

    url = "http://127.0.0.1:8080/data"
    policy = {
        "mode": "loopback",
        "allow_hosts": ["127.0.0.1"],
        "allow_ports": [8080],
    }

    def _invoke(self, action: str, url: str, policy: dict, **extra: object) -> None:
        with tempfile.TemporaryDirectory() as root:
            request = {
                "invoke_id": "unit",
                "policy": {"network": policy},
                "input": {"url": url, **extra},
                "paths": {"workspace_dir": root},
            }
            if action == "request":
                PLUGIN.handle_request_action(request)
            else:
                request["input"]["dest"] = "output.bin"
                PLUGIN.handle_download_action(request)

    def test_denied_before_resolution(self) -> None:
        """Invalid restrictions cannot fall back to the legacy any-mode switch."""
        cases = [
            (self.url, {"allow_hosts": None}),
            (self.url, {"allow_hosts": []}),
            (self.url, {"allow_hosts": "127.0.0.1"}),
            (self.url, {"allow_hosts": ["127.0.0.1", "192.0.2.1"]}),
            (self.url, {"allow_hosts": ["127.0.0.1", "localhost"]}),
            (self.url, {"allow_hosts": ["127.0.0.1", 1]}),
            (self.url, {"allow_ports": None}),
            (self.url, {"allow_ports": []}),
            (self.url, {"allow_ports": ["8080"]}),
            (self.url, {"allow_ports": [8080, True]}),
            (self.url, {"allow_ports": [8080, 65536]}),
            (self.url, {"allow_ports": [8080, 0]}),
            (self.url, {"tls_required": True}),
            (self.url, {"tls_required": "false"}),
            (self.url, {"max_redirects": -1}),
            (self.url, {"max_redirects": 6}),
            (self.url, {"mode": "none"}),
            ("http://localhost:8080", {}),
            ("https://example.invalid:8080", {}),
            ("http://127.0.0.2:8080", {}),
            ("http://127.0.0.1:8081", {}),
            ("http://127.0.0.1:0", {"allow_ports": [80]}),
            ("http://127.0.0.1:99999", {}),
            ("http://127.1:8080", {}),
            ("http://[::1%25lo]:8080", {"allow_hosts": ["::1"]}),
            ("http://[::ffff:127.0.0.1]:8080", {"allow_hosts": ["::ffff:127.0.0.1"]}),
        ]
        with mock.patch.dict("os.environ", HTTP_ALLOW_ANY="1"), mock.patch.object(
            socket, "getaddrinfo"
        ) as resolve, mock.patch.object(socket, "socket") as connect:
            for action in ("request", "download"):
                with self.assertRaises(PLUGIN.ValidationError):
                    self._invoke(action, self.url, {"mode": "loopback"})
                for url, changes in cases:
                    with self.subTest(action=action, url=url, changes=changes):
                        with self.assertRaises(
                            (PLUGIN.ValidationError, PLUGIN.HttpError)
                        ):
                            self._invoke(action, url, self.policy | changes)
                with self.assertRaises(PLUGIN.ValidationError):
                    self._invoke(
                        action, self.url, self.policy, headers={"Host": "other"}
                    )
            resolve.assert_not_called()
            connect.assert_not_called()

    def test_all_addresses_checked_before_connect(self) -> None:
        """A valid first reply cannot hide a changed IP or duplicate-IP port."""
        valid = (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 8080))
        for endpoint in (("192.0.2.1", 8080), ("127.0.0.2", 8080), ("127.0.0.1", 80)):
            records = [valid, (*valid[:4], endpoint)]
            with mock.patch.object(
                socket, "getaddrinfo", return_value=records
            ) as resolve, mock.patch.object(socket, "socket") as connect:
                for action in ("request", "download"):
                    with self.assertRaises((PLUGIN.ValidationError, PLUGIN.HttpError)):
                        self._invoke(action, self.url, self.policy)
                self.assertEqual(
                    resolve.call_args.kwargs["flags"], socket.AI_NUMERICHOST
                )
                connect.assert_not_called()

    def test_https_ipv6(self) -> None:
        """Allow the explicit IPv6 loopback literal and effective HTTPS port."""
        url = urlsplit("https://[::1]/")
        policy = dict(
            mode="loopback", allow_hosts=["::1"], allow_ports=[443], tls_required=True
        )
        PLUGIN.enforce_network_policy({"policy": {"network": policy}}, url)
        self.assertEqual(PLUGIN.host_header_value(url), "[::1]")
        records = PLUGIN.validate_resolved_addresses(url, policy)
        self.assertTrue(
            all(record["sockaddr"][:2] == ("::1", 443) for record in records)
        )

    def test_redirect_denial(self) -> None:
        """Neither action may forward headers to a new origin, even a listed one."""
        policy = self.policy | {"allow_ports": [8080, 8081]}
        for location in (
            "//example.invalid",
            "//127.0.0.2:8080",
            "//127.0.0.1:8081",
            "https://127.0.0.1:8080",
        ):
            for action in ("request", "download"):
                response = mock.Mock(status=307, headers={"Location": location})
                response.read.return_value = b""
                with mock.patch.object(
                    PLUGIN,
                    "open_http_exchange",
                    return_value=(mock.Mock(), response, self.url),
                ) as exchange, self.subTest(action=action, location=location):
                    with self.assertRaises((PLUGIN.ValidationError, PLUGIN.HttpError)):
                        self._invoke(action, self.url, policy)
                    exchange.assert_called_once()


if __name__ == "__main__":
    unittest.main()
