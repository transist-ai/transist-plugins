"""Offline broker, TLS, policy, and child environment contracts for Transist v0.3.0."""

import base64
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from urllib.parse import urlsplit

import support

PLUGINS = Path(__file__).resolve().parents[1] / "plugins"
sys.path.insert(0, str(PLUGINS / "http"))
import managed_connect as broker  # noqa: E402

NETWORK = dict(
    mode="managed",
    source="step",
    allow_hosts=["example.com"],
    allow_ports=[8443],
    tls_required=True,
    max_redirects=0,
)
PASSWORD = "a" * 64
BASIC = base64.b64encode(f"transist:{PASSWORD}".encode()).decode()
PROXY = f"http://transist:{PASSWORD}@127.0.0.1:"
ORIGIN = "https://example.com:8443"
GUARD = """
import sys, runpy
connections = []
def audit(event, args):
    if event == 'socket.getaddrinfo' or (
        event == 'socket.connect' and args[1] != ('127.0.0.1', int(sys.argv[2]))
    ):
        sys.exit(71)
    if event == 'socket.connect':
        connections.append(args[1])
        if len(connections) > int(sys.argv[3]):
            sys.exit(72)
sys.addaudithook(audit)
runpy.run_path(sys.argv[1], run_name="__main__")
"""


class PolicyTests(unittest.TestCase):
    def test_selected_copies(self) -> None:
        """All independently installable payloads include the reviewed bytes."""
        for name in (
            "openai.compatible",
            "anthropic",
            "jira.rest",
            "http",
            "git.cli",
            "freehand.cli",
        ):
            root = PLUGINS / name
            self.assertEqual(
                (root / "managed_connect.py").read_bytes(),
                Path(broker.__file__).read_bytes(),
            )
            self.assertIn("managed_connect.py", (root / "plugin.yaml").read_text())

    def test_deny_before_socket(self) -> None:
        """Neither ambient proxy settings nor partial policies authorize I/O."""
        url = urlsplit(ORIGIN)
        proxy = PROXY + "1234"
        with mock.patch.object(
            socket, "socket", side_effect=AssertionError
        ), mock.patch.dict(os.environ, {}, clear=True):
            for value in (
                "",
                proxy + "/",
                proxy + " ",
                PROXY + "012",
                PROXY + "65536",
                PROXY + "0",
                proxy.replace("127.0.0.1", "localhost"),
                proxy.replace(PASSWORD, "A" * 64),
                proxy.replace("transist", "other"),
                proxy.replace("http:", "https:"),
            ):
                os.environ.update(HTTPS_PROXY=value, https_proxy=value)
                with self.assertRaises(broker.Denied):
                    broker.connect(NETWORK, url, 1)
            os.environ["HTTPS_PROXY"] = proxy
            with self.assertRaises(broker.Denied):
                broker.connect(NETWORK, url, 1)
            os.environ["https_proxy"] = proxy
            for change in (
                dict(source="workflow"),
                dict(mode="any"),
                dict(tls_required=1),
                dict(max_redirects=False),
                dict(max_redirects=1),
                dict(allow_ports=[True, 8443]),
                dict(allow_hosts=["example.com", "bad.0xff"]),
                dict(allow_hosts=["example.com"] * 2),
                dict(allow_ports=[8443] * 2),
                dict(allow_ports=[]),
                dict(allow_hosts=[]),
            ):
                with self.assertRaises(broker.Denied):
                    broker.connect(NETWORK | change, url, 1)
            for target in (
                "http://example.com:8443",
                "https://example.com",
                "https://other.example:8443",
                "https://user@example.com:8443",
                "https://example.com.:8443",
                "https://127.0.0.1:8443",
            ):
                with self.assertRaises(broker.Denied):
                    broker.connect(NETWORK, urlsplit(target), 1)

    def test_git_environment(self) -> None:
        """Only managed Git gets preemptive Basic; captures cannot persist it."""
        git = support.load_plugin_module(PLUGINS / "git.cli")
        proxy = PROXY + "1234"
        with tempfile.TemporaryDirectory() as root, mock.patch.dict(
            os.environ,
            HTTPS_PROXY=proxy,
            https_proxy=proxy,
            GIT_HTTP_PROXY_AUTHMETHOD="other",
        ):
            request = support.app_invoke_request("current_branch", {}, root)
            for managed in (True, False):
                request["policy"] = {"network": NETWORK} if managed else {}
                child = subprocess.CompletedProcess([], 1, proxy, BASIC)
                with mock.patch.object(
                    git, "run_process", return_value=child
                ) as runner:
                    result = git.handle_request(request)
                env = runner.call_args.kwargs.get("env")
                if managed:
                    self.assertEqual(
                        env, dict(os.environ, GIT_HTTP_PROXY_AUTHMETHOD="basic")
                    )
                    self.assertNotIn(PASSWORD, json.dumps(result))
                    self.assertNotIn(BASIC.rstrip("="), json.dumps(result))
                else:
                    self.assertIsNone(env)
                self.assertEqual(os.environ["GIT_HTTP_PROXY_AUTHMETHOD"], "other")


class TransportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        """Build the standard-library peer and trust its public cert only in tests."""
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        binary = cls.root / "peer"
        subprocess.run(
            ["go", "build", "-o", binary, Path(__file__).with_name("managed_peer.go")],
            check=True,
            timeout=90,
            env=dict(os.environ, GOPROXY="off", GOTOOLCHAIN="local"),
        )
        peer = subprocess.Popen([binary], stdout=subprocess.PIPE)
        cls.addClassCleanup(peer.stdout.close)
        cls.addClassCleanup(peer.wait, 5)
        cls.addClassCleanup(peer.terminate)
        cls.port = int(peer.stdout.readline())
        cls.ca = cls.root / "peer.pem"
        with cls.ca.open("wb") as cert:
            for line in peer.stdout:
                cert.write(line)
                if line.startswith(b"-----END"):
                    break

    def invoke(
        self,
        name: str,
        action: str,
        payload: dict,
        *,
        trusted: bool = True,
        port: int = 0,
        timeout: int = 2000,
        max_connections: int = 1,
    ) -> dict:
        """Run an isolated APP process with target DNS and direct sockets forbidden."""
        port = port or self.port
        proxy = PROXY + str(port)
        request = support.app_invoke_request(action, payload, self.root)
        request["paths"]["workspace_dir"] = str(self.root)
        request.update(policy={"network": NETWORK}, max_timeout_ms=timeout)
        env = dict(
            HTTPS_PROXY=proxy,
            https_proxy=proxy,
            NO_PROXY="*",
            SSL_CERT_FILE=str(self.ca if trusted else self.root / "missing"),
            ANTHROPIC_API_KEY="fixture",
            OPENAI_COMPATIBLE_API_KEY="fixture",
            JIRA_AUTH_HEADER="Bearer fixture",
            HTTP_SECRET_1="Bearer fixture",
        )
        run = subprocess.run(
            [
                sys.executable,
                "-B",
                "-c",
                GUARD,
                PLUGINS / name / "plugin.py",
                str(port),
                str(max_connections),
            ],
            input="{}\n" + json.dumps(request) + "\n",
            text=True,
            capture_output=True,
            env=env,
            timeout=6,
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertFalse(run.stderr)
        for marker in (PASSWORD, BASIC, "Bearer fixture"):
            self.assertNotIn(marker, run.stdout)
        frames = [json.loads(line) for line in run.stdout.splitlines()]
        version = "0.2.1" if name in {"anthropic", "openai.compatible"} else "0.2.0"
        self.assertEqual(frames[0]["plugin"], {"id": name, "version": version})
        return frames[-1]

    http = dict(
        method="GET",
        url=ORIGIN + "/ok",
        secret_headers=[dict(header="Authorization", secret="HTTP_SECRET_1")],
    )

    def test_verified_exchange(self) -> None:
        """Require exact CONNECT, auth only inside TLS, SNI and bounded data."""
        chat = dict(model="test", messages=[dict(role="user", content="hello")])
        for name, action, payload in (
            ("openai.compatible", "chat_complete", dict(chat, base_url=ORIGIN + "/v1")),
            ("anthropic", "chat_complete", dict(chat, base_url=ORIGIN)),
            ("jira.rest", "get_issue", dict(site_url=ORIGIN, issue_key="TEST-1")),
            ("http", "request", self.http),
            ("http", "download", dict(self.http, dest="sample.json")),
        ):
            with self.subTest(name=name, action=action):
                result = self.invoke(name, action, payload)
                self.assertEqual(result["status"], "success", result)
        self.assertEqual(
            json.loads((self.root / "sample.json").read_text())["key"], "TEST-1"
        )

    def test_jira_direct_attachments(self) -> None:
        """Receive exact bytes, skip 303s and deny origins outside the Jira policy."""
        urls = [
            ORIGIN + "/jira/rest/api/3/attachment/content/10000",
            ORIGIN
            + "/rest/api/3/attachment/content/10001"
            + "?redirect=true&keep=a%2Fb&redirect=1",
            ORIGIN + "/rest/api/3/attachment/content/10002",
            "https://cdn.example.com:8443/rest/api/3/attachment/content/10000",
        ]
        attachments = [
            dict(
                id=str(i),
                filename=f"{i}.txt",
                mime_type="text/plain",
                size=4,
                content_url=url,
            )
            for i, url in enumerate(urls)
        ]
        (self.root / "issue.json").write_text(json.dumps({"attachments": attachments}))
        result = self.invoke(
            "jira.rest",
            "download_attachments",
            dict(jira_issue_file="issue.json", output_dir="files", max_bytes=4),
            max_connections=3,
        )
        self.assertEqual(result["status"], "success", result)
        folder = self.root / "files"
        manifest = json.loads((folder / "manifest.json").read_text())
        self.assertEqual(
            [x["local_path"] for x in manifest["downloaded"]], ["0.txt", "1.txt"]
        )
        for name in ("0.txt", "1.txt"):
            self.assertEqual((folder / name).read_bytes(), b"a\x00\xffb")
        self.assertEqual(
            [(x["id"], x["reason"]) for x in manifest["skipped"]],
            [("2", "fetch_failed"), ("3", "fetch_failed")],
        )
        self.assertEqual(
            {p.name for p in folder.iterdir()}, {"0.txt", "1.txt", "manifest.json"}
        )

    def test_transport_denials(self) -> None:
        """Bound output and deny untrusted TLS, redirects and framing overrides."""
        capped = self.invoke("http", "request", dict(self.http, max_response_bytes=1))
        self.assertTrue(capped["output"]["truncated"])
        self.assertEqual(capped["output"]["body_bytes"], 1)
        for change in (
            dict(url=ORIGIN + "/redirect"),
            dict(headers={"Host": "other"}),
            dict(headers={"proxy-authorization": "bad"}),
        ):
            self.assertEqual(
                self.invoke("http", "request", self.http | change)["status"], "failed"
            )
        self.assertEqual(
            self.invoke("http", "request", self.http, trusted=False)["status"], "failed"
        )

    def test_reflection(self) -> None:
        """Do not publish reflected credentials in APP output or files."""
        for action in ("request", "download"):
            payload = dict(self.http, url=ORIGIN + "/reflect")
            if action == "download":
                payload["dest"] = "denied.txt"
            self.assertEqual(self.invoke("http", action, payload)["status"], "failed")
        self.assertFalse((self.root / "denied.txt").exists())
        payload = dict(
            base_url=ORIGIN + "/reflect",
            model="test",
            messages=[dict(role="user", content="hello")],
        )
        self.assertEqual(
            self.invoke("openai.compatible", "chat_complete", payload)["status"],
            "failed",
        )

    def test_broker_timeout_and_rejection(self) -> None:
        """Never reflect a proxy diagnostic or retry after a refused tunnel."""
        for reject in (False, True):
            with socket.socket() as listener:
                listener.bind(("127.0.0.1", 0))
                listener.listen()
                listener.settimeout(3)
                import concurrent.futures

                with concurrent.futures.ThreadPoolExecutor(1) as pool:
                    result = pool.submit(
                        self.invoke,
                        "http",
                        "request",
                        self.http,
                        port=listener.getsockname()[1],
                        timeout=400,
                    )
                    with listener.accept()[0] as raw:
                        raw.settimeout(2)
                        self.assertNotIn(b"Bearer fixture", raw.recv(8192))
                        if reject:
                            raw.sendall(f"HTTP/1.1 407 {PASSWORD}\r\n\r\n".encode())
                        self.assertEqual(
                            result.result()["error"]["code"],
                            "transport_error" if reject else "timeout_error",
                        )


if __name__ == "__main__":
    unittest.main()
