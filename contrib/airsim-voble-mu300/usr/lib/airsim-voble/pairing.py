"""VoBLE pairing and authenticated-session cryptography."""
from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric.x25519 import (
    X25519PrivateKey,
    X25519PublicKey,
)
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

PREFIX = b"AirSIM/VoBLE/v1/"
PROTOCOL_VERSION = b"\x01"


@dataclass(frozen=True)
class PairingMaterial:
    pairing_key: bytes
    sas: str


@dataclass(frozen=True)
class SessionKeys:
    control: bytes
    media: bytes
    reconnect: bytes


def random_bytes(count: int) -> bytes:
    return secrets.token_bytes(count)


def public_key(private_key: bytes) -> bytes:
    return X25519PrivateKey.from_private_bytes(private_key).public_key().public_bytes_raw()


def generate_keypair() -> tuple[bytes, bytes]:
    private = X25519PrivateKey.generate()
    return private.private_bytes_raw(), private.public_key().public_bytes_raw()


def _field(value: bytes) -> bytes:
    if len(value) > 0xFFFF:
        raise ValueError("transcript field too large")
    return len(value).to_bytes(2, "big") + value


def encode_transcript(
    android_identity: str,
    android_public_key: bytes,
    iphone_public_key: bytes,
    android_nonce: bytes,
    iphone_nonce: bytes,
) -> bytes:
    identity = android_identity.encode("utf-8")
    if not identity or len(identity) > 0xFFFF:
        raise ValueError("invalid peer identity")
    if any(len(value) != 32 for value in (android_public_key, iphone_public_key, android_nonce, iphone_nonce)):
        raise ValueError("invalid pairing transcript key/nonce length")
    return b"".join(
        _field(value)
        for value in (
            PROTOCOL_VERSION,
            identity,
            android_public_key,
            iphone_public_key,
            android_nonce,
            iphone_nonce,
        )
    )


def _hkdf(input_key: bytes, salt: bytes, info: bytes, length: int = 32) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(input_key)


def _hmac(key: bytes, message: bytes) -> bytes:
    return hmac.new(key, message, hashlib.sha256).digest()


def authentication_tag(message: bytes, key: bytes) -> bytes:
    if len(key) != 32:
        raise ValueError("invalid authentication key")
    return _hmac(key, message)[:16]


def verify_tag(message: bytes, tag: bytes, key: bytes) -> bool:
    if len(tag) != 16:
        return False
    return hmac.compare_digest(authentication_tag(message, key), tag)


def authentication_message(nonce: bytes, timestamp_ms: int, envelope_prefix: bytes) -> bytes:
    if len(nonce) > 0xFFFF:
        raise ValueError("nonce too long")
    timestamp = int(timestamp_ms) & 0xFFFFFFFFFFFFFFFF
    return (
        len(nonce).to_bytes(2, "big")
        + nonce
        + timestamp.to_bytes(8, "big")
        + envelope_prefix
    )


def derive_pairing(
    private_key: bytes,
    peer_public_key: bytes,
    transcript: bytes,
) -> PairingMaterial:
    if len(private_key) != 32 or len(peer_public_key) != 32:
        raise ValueError("invalid X25519 key")
    shared = X25519PrivateKey.from_private_bytes(private_key).exchange(
        X25519PublicKey.from_public_bytes(peer_public_key)
    )
    salt = hashlib.sha256(transcript).digest()
    pairing_key = _hkdf(shared, salt, PREFIX + b"pairing", 32)
    digest = _hmac(pairing_key, PREFIX + b"sas" + transcript)
    sas = (int.from_bytes(digest[:4], "big") % 1_000_000)
    return PairingMaterial(pairing_key, f"{sas:06d}")


def derive_session_keys(
    pairing_key: bytes, session_id: bytes, call_id: str, generation: int
) -> SessionKeys:
    if len(pairing_key) != 32 or not session_id or len(session_id) > 0xFFFF:
        raise ValueError("invalid session inputs")
    call_bytes = call_id.encode("utf-8")
    if len(call_bytes) > 0xFFFF:
        raise ValueError("call id too long")
    context = (
        len(session_id).to_bytes(2, "big")
        + session_id
        + len(call_bytes).to_bytes(2, "big")
        + call_bytes
        + (int(generation) & 0xFFFFFFFFFFFFFFFF).to_bytes(8, "big")
    )
    salt = hashlib.sha256(context).digest()

    def derive(label: bytes) -> bytes:
        return _hkdf(pairing_key, salt, PREFIX + label, 32)

    return SessionKeys(
        control=derive(b"control"),
        media=derive(b"media"),
        reconnect=derive(b"reconnect"),
    )


def reconnect_tag(pairing_key: bytes, transcript: bytes) -> bytes:
    return authentication_tag(PREFIX + b"reconnect" + transcript, pairing_key)


def confirmation_tag(pairing_key: bytes, challenge_id: str) -> bytes:
    if not challenge_id:
        raise ValueError("challenge id is required")
    return authentication_tag(PREFIX + b"ready" + challenge_id.encode("utf-8"), pairing_key)


class ReplayWindow:
    """Bounded replay cache matching the Android/iOS VoBLE implementation."""

    def __init__(self, maximum_age_ms: int = 30_000, capacity: int = 256):
        self.maximum_age_ms = maximum_age_ms
        self.capacity = capacity
        self._order: list[bytes] = []
        self._observed: set[bytes] = set()
        self.revoked = False

    def accept(self, nonce: bytes, timestamp_ms: int, now_ms: int) -> bool:
        if (
            self.revoked
            or not nonce
            or timestamp_ms < now_ms - self.maximum_age_ms
            or timestamp_ms > now_ms + 5_000
            or nonce in self._observed
        ):
            return False
        self._observed.add(nonce)
        self._order.append(nonce)
        if len(self._order) > self.capacity:
            self._observed.discard(self._order.pop(0))
        return True

    def revoke(self) -> None:
        self.revoked = True
        self._order.clear()
        self._observed.clear()
