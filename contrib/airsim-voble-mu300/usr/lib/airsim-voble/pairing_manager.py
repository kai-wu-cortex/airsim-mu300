"""Server side of the AirSIM VoBLE pairing handshake and credential store."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import tempfile
import threading
import time

from pairing import (
    PairingMaterial,
    authentication_tag,
    confirmation_tag,
    derive_pairing,
    derive_session_keys,
    encode_transcript,
    generate_keypair,
    reconnect_tag,
    verify_tag,
)
from protocol import ControlEnvelope, ProtocolError
from wire import b64url_decode, b64url_encode


class PairingError(Exception):
    pass


@dataclass
class Challenge:
    id: str
    identity: str
    private_key: bytes
    public_key: bytes
    nonce: bytes
    expires_at_ms: int


def _b64(value: bytes) -> str:
    return b64url_encode(value)


def _unb64(value: str) -> bytes:
    try:
        return b64url_decode(value)
    except Exception as error:
        raise PairingError("invalid base64") from error


class PairingManager:
    def __init__(
        self,
        store_path: Path,
        identity: str,
        *,
        lifetime_ms: int = 120_000,
        reconnect_grace_ms: int = 3_600_000,
        clock=lambda: int(time.time() * 1000),
    ):
        self.store_path = Path(store_path)
        self.identity = identity
        self.lifetime_ms = lifetime_ms
        self.reconnect_grace_ms = reconnect_grace_ms
        self.clock = clock
        self._pending: dict[str, Challenge] = {}
        self._replay: dict[str, object] = {}
        self._lock = threading.RLock()
        self._peers = self._load()

    # ---- persistence -------------------------------------------------
    def _load(self) -> dict[str, dict]:
        try:
            raw = json.loads(self.store_path.read_text())
            peers = raw.get("peers", {})
            if not isinstance(peers, dict):
                return {}
            return peers
        except FileNotFoundError:
            return {}
        except Exception:
            return {}

    def _save(self) -> None:
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        data = {"version": 1, "peers": self._peers}
        fd, temp = tempfile.mkstemp(prefix="pairings-", dir=str(self.store_path.parent))
        try:
            with os.fdopen(fd, "w") as handle:
                json.dump(data, handle, sort_keys=True)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(temp, 0o600)
            os.replace(temp, self.store_path)
        finally:
            try:
                os.unlink(temp)
            except FileNotFoundError:
                pass

    def pairing_key(self, identity: str | None = None) -> bytes | None:
        with self._lock:
            entry = self._peers.get(identity or self.identity)
            if not entry:
                return None
            try:
                value = b64url_decode(entry["pairing_key"])
            except Exception:
                return None
            return value if len(value) == 32 else None

    def has_pairing(self) -> bool:
        return self.pairing_key() is not None

    def revoke(self, identity: str | None = None) -> None:
        with self._lock:
            self._peers.pop(identity or self.identity, None)
            self._save()
            window = self._replay.pop(identity or self.identity, None)
            if window is not None:
                window.revoke()

    # ---- pairing challenge -------------------------------------------
    def begin(self) -> dict:
        with self._lock:
            now = self.clock()
            private, public = generate_keypair()
            challenge = Challenge(
                id=os.urandom(16).hex(),
                identity=self.identity,
                private_key=private,
                public_key=public,
                nonce=os.urandom(32),
                expires_at_ms=now + self.lifetime_ms,
            )
            self._pending[challenge.id] = challenge
            # Bound abandoned challenges.
            for key, value in list(self._pending.items()):
                if value.expires_at_ms < now:
                    self._pending.pop(key, None)
            return {
                "version": 1,
                "op": "begin",
                "challenge_id": challenge.id,
                "android_identity": challenge.identity,
                "android_public": _b64(challenge.public_key),
                "android_nonce": _b64(challenge.nonce),
                "expires_at_ms": challenge.expires_at_ms,
            }

    def _challenge(
        self,
        challenge_id: str,
        iphone_public: bytes,
        iphone_nonce: bytes,
        now: int,
    ) -> tuple[Challenge, bytes, PairingMaterial]:
        challenge = self._pending.get(challenge_id)
        if challenge is None:
            raise PairingError("unknown pairing challenge")
        if now > challenge.expires_at_ms:
            self._pending.pop(challenge_id, None)
            raise PairingError("pairing challenge expired")
        if len(iphone_public) != 32 or len(iphone_nonce) != 32:
            raise PairingError("invalid pairing key or nonce")
        transcript = encode_transcript(
            challenge.identity,
            challenge.public_key,
            iphone_public,
            challenge.nonce,
            iphone_nonce,
        )
        material = derive_pairing(challenge.private_key, iphone_public, transcript)
        return challenge, transcript, material

    def preview(self, challenge_id: str, iphone_public: bytes, iphone_nonce: bytes) -> PairingMaterial:
        with self._lock:
            _, _, material = self._challenge(
                challenge_id, iphone_public, iphone_nonce, self.clock()
            )
            return material

    def confirm(
        self,
        challenge_id: str,
        iphone_public: bytes,
        iphone_nonce: bytes,
        sas: str,
    ) -> PairingMaterial:
        with self._lock:
            challenge, transcript, material = self._challenge(
                challenge_id, iphone_public, iphone_nonce, self.clock()
            )
            self._pending.pop(challenge_id, None)
            if self.pairing_key(challenge.identity) is not None:
                raise PairingError("peer is already paired; authenticated reconnect required")
            if not sas or not _constant_time_equal(material.sas, sas):
                raise PairingError("pairing confirmation failed")
            self._store_pairing(material)
            return material

    def confirm_reconnect(
        self,
        challenge_id: str,
        iphone_public: bytes,
        iphone_nonce: bytes,
        reconnect: bytes,
    ) -> PairingMaterial:
        with self._lock:
            challenge, transcript, material = self._challenge(
                challenge_id, iphone_public, iphone_nonce, self.clock()
            )
            self._pending.pop(challenge_id, None)
            existing = self._reconnect_keys(self.clock())
            if not existing:
                raise PairingError("peer is not paired")
            if reconnect is None or not any(
                verify_tag(b"AirSIM/VoBLE/v1/reconnect" + transcript, reconnect, key)
                for key in existing
            ):
                raise PairingError("reconnect authentication failed")
            self._store_pairing(material)
            return material

    def _reconnect_keys(self, now: int) -> list[bytes]:
        entry = self._peers.get(self.identity)
        if not isinstance(entry, dict):
            return []
        keys: list[bytes] = []
        current = self._entry_key(entry)
        if current is not None:
            keys.append(current)
        history = entry.get("pairing_history")
        if isinstance(history, list):
            for item in history:
                if not isinstance(item, dict):
                    continue
                created = item.get("created_at_ms")
                if not isinstance(created, int) or now - created > self.reconnect_grace_ms:
                    continue
                key = self._entry_key(item)
                if key is not None:
                    keys.append(key)
        return keys

    @staticmethod
    def _entry_key(entry: dict) -> bytes | None:
        value = entry.get("pairing_key")
        if not isinstance(value, str):
            return None
        try:
            key = b64url_decode(value)
        except Exception:
            return None
        return key if len(key) == 32 else None

    def _store_pairing(self, material: PairingMaterial) -> None:
        now = self.clock()
        previous = self._peers.get(self.identity)
        history: list[dict] = []
        if isinstance(previous, dict):
            previous_current = previous.get("pairing_key")
            if isinstance(previous_current, str):
                history.append(
                    {
                        "pairing_key": previous_current,
                        "created_at_ms": previous.get("created_at_ms", now),
                    }
                )
            previous_history = previous.get("pairing_history")
            if isinstance(previous_history, list):
                history.extend(item for item in previous_history if isinstance(item, dict))
        seen: set[str] = set()
        trimmed: list[dict] = []
        current_encoded = _b64(material.pairing_key)
        for item in history:
            encoded = item.get("pairing_key")
            if not isinstance(encoded, str) or encoded in seen or encoded == current_encoded:
                continue
            seen.add(encoded)
            created = item.get("created_at_ms")
            if not isinstance(created, int):
                created = now
            if now - created > self.reconnect_grace_ms:
                continue
            trimmed.append({"pairing_key": encoded, "created_at_ms": created})
            if len(trimmed) >= 8:
                break
        self._peers[self.identity] = {
            "pairing_key": current_encoded,
            "created_at_ms": now,
            "pairing_history": trimmed,
        }
        self._save()
        from pairing import ReplayWindow

        self._replay[self.identity] = ReplayWindow()

    def ready_payload(self, challenge_id: str, material: PairingMaterial) -> dict:
        return {
            "version": 1,
            "ready": True,
            "sas": material.sas,
            "confirmation_tag": _b64(confirmation_tag(material.pairing_key, challenge_id)),
        }

    # ---- authenticated control --------------------------------------
    def authenticate_control(self, envelope: ControlEnvelope) -> tuple[dict, object]:
        """Validate a control envelope and return its plaintext JSON + keys."""
        with self._lock:
            pairing_key = self.pairing_key()
            if pairing_key is None:
                raise PairingError("peer is not paired")
            try:
                body = json.loads(envelope.ciphertext.decode("utf-8"))
            except Exception as error:
                raise PairingError("invalid control JSON") from error
            if not isinstance(body, dict):
                raise PairingError("invalid control body")
            timestamp = body.get("timestamp_ms")
            if not isinstance(timestamp, int):
                raise PairingError("missing control timestamp")
            keys = derive_session_keys(
                pairing_key, envelope.session_id, envelope.call_id, envelope.generation
            )
            _prefix = envelope_prefix(envelope)
            from pairing import authentication_message

            message = authentication_message(envelope.nonce, timestamp, _prefix)
            if not verify_tag(message, envelope.authentication_tag, keys.control):
                raise PairingError("control authentication failed")
            from pairing import ReplayWindow

            window = self._replay.get(self.identity)
            if window is None:
                window = ReplayWindow()
                self._replay[self.identity] = window
            if not window.accept(envelope.nonce, timestamp, self.clock()):
                raise PairingError("control replay rejected")
            return body, keys


def envelope_prefix(envelope: ControlEnvelope) -> bytes:
    from protocol import encode_control

    return encode_control(envelope)[:-16]


def _constant_time_equal(first: str, second: str) -> bool:
    return hashlib.sha256(first.encode()).digest() == hashlib.sha256(second.encode()).digest()
