"""Shared hardened JSON-RPC client for `codex app-server --stdio`."""

import json
import os
from pathlib import Path
import selectors
import shutil
import subprocess
import time


def find_codex(explicit=None):
    if explicit:
        return str(explicit)
    found = shutil.which("codex")
    if found:
        return found
    fallback = Path.home() / ".local/bin/codex"
    if fallback.is_file() and os.access(fallback, os.X_OK):
        return str(fallback)
    raise FileNotFoundError("codex is missing; run agents/codex/install.sh first")


class CodexAppServer:
    """Context manager wrapping one `codex app-server --stdio` session with deadlines and cleanup."""

    def __init__(self, codex_home, cli=None, client_name="dotfiles", timeout=30, env=None):
        self.codex_home = Path(codex_home)
        self.cli = find_codex(cli)
        self.client_name = client_name
        self.timeout = timeout
        self.env = dict(os.environ if env is None else env, CODEX_HOME=str(self.codex_home))
        self.proc = None
        self.selector = None
        self.buffered = b""
        self.next_id = 0

    def __enter__(self):
        self.proc = subprocess.Popen(
            [self.cli, "app-server", "--stdio"],
            env=self.env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        self.selector = selectors.DefaultSelector()
        self.selector.register(self.proc.stdout, selectors.EVENT_READ)
        try:
            self.request("initialize", {"clientInfo": {"name": self.client_name, "version": "1.0.0"}})
            self.notify("initialized")
        except BaseException:
            self.close()
            raise
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()

    def _send(self, message):
        self.proc.stdin.write((json.dumps(message) + "\n").encode("utf-8"))
        self.proc.stdin.flush()

    def notify(self, method, params=None):
        payload = {"method": method}
        if params is not None:
            payload["params"] = params
        self._send(payload)

    def request(self, method, params):
        self.next_id += 1
        req_id = self.next_id
        self._send({"id": req_id, "method": method, "params": params})
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            if b"\n" not in self.buffered:
                remaining = max(0.05, min(1.0, deadline - time.monotonic()))
                if not self.selector.select(remaining):
                    continue
                chunk = os.read(self.proc.stdout.fileno(), 65536)
                if not chunk:
                    raise RuntimeError("Codex app-server closed during " + method)
                self.buffered += chunk
                continue
            line, self.buffered = self.buffered.split(b"\n", 1)
            if not line.strip():
                continue
            response = json.loads(line)
            if response.get("id") != req_id:
                continue
            if "error" in response:
                raise RuntimeError("Codex " + method + " failed: " + str(response["error"]))
            return response.get("result", {})
        raise TimeoutError("Timed out waiting for Codex " + method)

    def close(self):
        if self.selector is not None:
            try:
                self.selector.close()
            except Exception:
                pass
            self.selector = None
        if self.proc is not None:
            proc = self.proc
            self.proc = None
            try:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
            except OSError:
                pass
            for stream in (proc.stdin, proc.stdout):
                if stream is not None:
                    try:
                        stream.close()
                    except OSError:
                        pass
