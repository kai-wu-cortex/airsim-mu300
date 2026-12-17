"""Minimal client for the U30 AirSIM local agent and PCM bridge."""
from __future__ import annotations

import json
import socket
import urllib.error
import urllib.parse
import urllib.request


class AirsimError(Exception):
    pass


class AirsimLocal:
    def __init__(
        self,
        *,
        status_base: str = "http://127.0.0.1:7581",
        agent_base: str = "http://127.0.0.1:8575",
        pcm_host: str = "127.0.0.1",
        pcm_port: int = 7580,
    ):
        self.status_base = status_base.rstrip("/")
        self.agent_base = agent_base.rstrip("/")
        self.pcm_host = pcm_host
        self.pcm_port = pcm_port

    # ---- HTTP helpers -------------------------------------------------
    def _request(self, url: str, payload: dict | None = None, timeout: float = 3.0) -> dict:
        data = None
        headers = {"Accept": "application/json"}
        if payload is not None:
            data = json.dumps(payload, separators=(",", ":")).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(url, data=data, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                body = response.read()
        except urllib.error.HTTPError as error:
            body = error.read()
            try:
                detail = json.loads(body.decode("utf-8"))
            except Exception:
                detail = {}
            message = detail.get("error") if isinstance(detail, dict) else None
            raise AirsimError(message or f"AirSIM agent HTTP {error.code}") from error
        except Exception as error:
            raise AirsimError(str(error)) from error
        try:
            value = json.loads(body.decode("utf-8"))
        except Exception as error:
            raise AirsimError("invalid AirSIM agent response") from error
        if isinstance(value, dict) and value.get("error"):
            raise AirsimError(str(value["error"]))
        return value

    def status(self) -> dict:
        return self._request(self.status_base + "/status", timeout=2.0)

    def health(self) -> dict:
        return self._request(self.agent_base + "/api/health", timeout=3.0)

    # ---- call API ----------------------------------------------------
    def calls_status(self) -> dict:
        return self._request(self.agent_base + "/api/calls/status", timeout=3.0)

    def calls_events(self, after: int, timeout_ms: int = 1000) -> dict:
        query = urllib.parse.urlencode({"after": str(after), "timeout_ms": str(timeout_ms)})
        return self._request(
            f"{self.agent_base}/api/calls/events?{query}",
            timeout=max(3.0, timeout_ms / 1000.0 + 2.0),
        )

    def dial(self, number: str, operation_id: str = "") -> dict:
        payload = {"number": number}
        if operation_id:
            payload["operation_id"] = operation_id
        return self._request(
            self.agent_base + "/api/calls/dial", payload, timeout=7.0
        )

    def answer(self, call_id: str) -> dict:
        return self._request(
            self.agent_base + "/api/calls/answer", {"call_id": call_id}, timeout=7.0
        )

    def reject(self, call_id: str) -> dict:
        return self._request(
            self.agent_base + "/api/calls/reject", {"call_id": call_id}, timeout=7.0
        )

    def hangup(self, call_id: str) -> dict:
        return self._request(
            self.agent_base + "/api/calls/hangup", {"call_id": call_id}, timeout=7.0
        )

    def dtmf(self, call_id: str, digit: str) -> dict:
        return self._request(
            self.agent_base + "/api/calls/dtmf",
            {"call_id": call_id, "digit": digit},
            timeout=5.0,
        )

    # ---- PCM bridge --------------------------------------------------
    def open_pcm(self, timeout: float = 8.0) -> "PCMBridge":
        bridge = PCMBridge(self.pcm_host, self.pcm_port, timeout)
        bridge.open()
        return bridge


class PCMBridge:
    """Authenticated local AirSIM PCM stream (S16LE/8kHz/mono, 20 ms)."""

    HELLO = b"AIRSIMPCM1\n"
    READY = b"AIRSIMREADY"
    FRAME = 320

    def __init__(self, host: str, port: int, timeout: float = 8.0):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.socket: socket.socket | None = None

    def open(self) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(self.timeout)
        sock.connect((self.host, self.port))
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        sock.sendall(self.HELLO)
        response = bytearray()
        while len(response) < len(self.READY):
            chunk = sock.recv(len(self.READY) - len(response))
            if not chunk:
                raise AirsimError("PCM bridge closed during handshake")
            response.extend(chunk)
        if bytes(response) != self.READY:
            raise AirsimError("PCM bridge handshake failed")
        sock.settimeout(None)
        self.socket = sock

    @property
    def ready(self) -> bool:
        return self.socket is not None

    def read_frame(self) -> bytes:
        if self.socket is None:
            raise AirsimError("PCM bridge is not open")
        data = bytearray()
        while len(data) < self.FRAME:
            chunk = self.socket.recv(self.FRAME - len(data))
            if not chunk:
                raise EOFError("PCM bridge ended")
            data.extend(chunk)
        return bytes(data)

    def write(self, data: bytes) -> None:
        if self.socket is None:
            raise AirsimError("PCM bridge is not open")
        self.socket.sendall(data)

    def close(self) -> None:
        sock = self.socket
        self.socket = None
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass
