"""Wire-format helpers shared by the VoBLE pairing endpoints."""
from __future__ import annotations

import base64


def b64url_encode(value: bytes) -> str:
    """Encode like the AirSIM clients: URL-safe Base64 without padding."""
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def b64url_decode(value: str) -> bytes:
    """Decode official URL-safe fields and tolerate standard padded Base64."""
    if not isinstance(value, str):
        raise ValueError("base64 field must be a string")
    text = value.strip()
    if not text:
        raise ValueError("empty base64 field")
    text += "=" * ((4 - len(text) % 4) % 4)
    return base64.b64decode(text, altchars=b"-_", validate=True)
