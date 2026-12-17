"""AirSIM VoBLE wire protocol primitives.

This module implements the framing, message reassembly, control-envelope and
G.711 audio packet formats used by the AirSIM iPhone VoBLE client.  The
authoritative reference is the AirSIM client repository (Android VoBLEProtocol
and iOS VoBLEProtocol.swift).  Crypto operations live in pairing.py.
"""
from __future__ import annotations

from dataclasses import dataclass
import struct
import time

VERSION = 1

TYPE_AUDIO = 1
MESSAGE_PAIRING = 1
MESSAGE_CONTROL = 2

MESSAGE_HEADER_LENGTH = 8
MAX_MESSAGE_LENGTH = 4096
MAX_FRAGMENT_COUNT = 64
MAX_PAYLOAD_LENGTH = 512
AUTH_TAG_LENGTH = 16
AUDIO_HEADER_LENGTH = 18
CONTROL_HEADER_LENGTH = 18

CODEC_G711_MULAW = 1

FLAG_START = 1 << 0
FLAG_END = 1 << 1
FLAG_SILENCE = 1 << 2
FLAG_DISCONTINUITY = 1 << 3
FLAG_FEC = 1 << 4


class ProtocolError(ValueError):
    pass


def _check(condition: bool, message: str) -> None:
    if not condition:
        raise ProtocolError(message)


@dataclass(frozen=True)
class Message:
    type: int
    message_id: int
    payload: bytes


def encode_message_fragments(
    message: bytes, message_type: int, message_id: int, maximum_packet_length: int
) -> list[bytes]:
    _check(
        isinstance(message, (bytes, bytearray)) and len(message) <= MAX_MESSAGE_LENGTH,
        "message too large",
    )
    _check(message_type in (MESSAGE_PAIRING, MESSAGE_CONTROL), "invalid message type")
    _check(0 <= message_id <= 0xFFFF, "invalid message id")
    capacity = maximum_packet_length - MESSAGE_HEADER_LENGTH
    _check(capacity > 0, "packet length cannot hold message header")
    count = max(1, (len(message) + capacity - 1) // capacity)
    _check(count <= MAX_FRAGMENT_COUNT, "too many message fragments")
    result = []
    for index in range(count):
        lower = index * capacity
        upper = min(len(message), lower + capacity)
        header = bytes(
            (
                0xD4,
                0x6B,
                VERSION,
                message_type,
                (message_id >> 8) & 0xFF,
                message_id & 0xFF,
                index,
                count,
            )
        )
        result.append(header + message[lower:upper])
    return result


class MessageReassembler:
    """Reassembles application messages from characteristic fragments."""

    def __init__(self, lifetime_seconds: float = 2.0):
        self.lifetime = lifetime_seconds
        self._partials: dict[tuple[int, int], dict] = {}

    def _expire(self, now: float) -> None:
        cutoff = now - self.lifetime
        self._partials = {
            key: value
            for key, value in self._partials.items()
            if value["first_seen"] >= cutoff
        }

    def append(self, fragment: bytes, now: float | None = None) -> Message | None:
        now = time.monotonic() if now is None else now
        self._expire(now)
        _check(len(fragment) >= MESSAGE_HEADER_LENGTH, "message fragment too small")
        _check(fragment[0] == 0xD4 and fragment[1] == 0x6B, "invalid message magic")
        _check(fragment[2] == VERSION, "unsupported message version")
        message_type = fragment[3]
        _check(message_type in (MESSAGE_PAIRING, MESSAGE_CONTROL), "invalid message type")
        message_id = (fragment[4] << 8) | fragment[5]
        index = fragment[6]
        count = fragment[7]
        _check(0 < count <= MAX_FRAGMENT_COUNT and index < count, "invalid message fragment")
        key = (message_type, message_id)
        partial = self._partials.get(key)
        if partial is None:
            partial = {"first_seen": now, "count": count, "fragments": {}}
            self._partials[key] = partial
        if partial["count"] != count:
            self._partials.pop(key, None)
            raise ProtocolError("inconsistent message fragment count")
        partial["fragments"][index] = fragment[MESSAGE_HEADER_LENGTH:]
        if len(partial["fragments"]) != count:
            return None
        payload = bytearray()
        for part in range(count):
            value = partial["fragments"].get(part)
            if value is None:
                return None
            payload.extend(value)
            _check(len(payload) <= MAX_MESSAGE_LENGTH, "message too large")
        self._partials.pop(key, None)
        return Message(message_type, message_id, bytes(payload))


@dataclass(frozen=True)
class ControlEnvelope:
    command: str
    call_id: str
    generation: int
    session_id: bytes
    nonce: bytes
    ciphertext: bytes
    authentication_tag: bytes


def encode_control(envelope: ControlEnvelope) -> bytes:
    command = envelope.command.encode("utf-8")
    call_id = envelope.call_id.encode("utf-8")
    _check(len(command) <= 255 and len(call_id) <= 255, "control string too long")
    _check(
        len(envelope.session_id) <= 255
        and len(envelope.nonce) <= 255
        and len(envelope.ciphertext) <= 0xFFFF,
        "control field too long",
    )
    _check(len(envelope.authentication_tag) == AUTH_TAG_LENGTH, "invalid control tag")
    _check(0 <= envelope.generation <= 0xFFFFFFFFFFFFFFFF, "invalid generation")
    header = bytearray(CONTROL_HEADER_LENGTH)
    header[0] = 0xC3
    header[1] = 0x7E
    header[2] = VERSION
    header[3] = 2
    struct.pack_into(">Q", header, 4, envelope.generation)
    header[12] = len(envelope.session_id)
    header[13] = len(envelope.nonce)
    header[14] = len(command)
    header[15] = len(call_id)
    struct.pack_into(">H", header, 16, len(envelope.ciphertext))
    return (
        bytes(header)
        + envelope.session_id
        + envelope.nonce
        + command
        + call_id
        + envelope.ciphertext
        + envelope.authentication_tag
    )


def decode_control(data: bytes) -> ControlEnvelope:
    _check(len(data) >= CONTROL_HEADER_LENGTH + AUTH_TAG_LENGTH, "control packet too small")
    _check(data[0] == 0xC3 and data[1] == 0x7E, "invalid control magic")
    _check(data[2] == VERSION, "unsupported control version")
    _check(data[3] == 2, "invalid control type")
    generation = struct.unpack_from(">Q", data, 4)[0]
    session_len = data[12]
    nonce_len = data[13]
    command_len = data[14]
    call_id_len = data[15]
    ciphertext_len = struct.unpack_from(">H", data, 16)[0]
    expected = (
        CONTROL_HEADER_LENGTH
        + session_len
        + nonce_len
        + command_len
        + call_id_len
        + ciphertext_len
        + AUTH_TAG_LENGTH
    )
    _check(len(data) == expected, "invalid control length")
    offset = CONTROL_HEADER_LENGTH

    def take(count: int) -> bytes:
        nonlocal offset
        value = data[offset : offset + count]
        offset += count
        return value

    session_id = take(session_len)
    nonce = take(nonce_len)
    try:
        command = take(command_len).decode("utf-8")
        call_id = take(call_id_len).decode("utf-8")
    except UnicodeDecodeError as error:
        raise ProtocolError("invalid control UTF-8") from error
    ciphertext = take(ciphertext_len)
    tag = take(AUTH_TAG_LENGTH)
    return ControlEnvelope(
        command=command,
        call_id=call_id,
        generation=generation,
        session_id=session_id,
        nonce=nonce,
        ciphertext=ciphertext,
        authentication_tag=tag,
    )


@dataclass(frozen=True)
class AudioPacket:
    flags: int
    codec: int
    stream_id: int
    sequence: int
    sample_timestamp: int
    payload: bytes
    authentication_tag: bytes


def encode_audio_fragments(packet: AudioPacket, maximum_packet_length: int) -> list[bytes]:
    _check(len(packet.payload) <= MAX_PAYLOAD_LENGTH, "audio payload too large")
    _check(len(packet.authentication_tag) == AUTH_TAG_LENGTH, "invalid audio tag")
    _check(packet.codec == CODEC_G711_MULAW, "unsupported audio codec")
    for name, value, maximum in (
        ("flags", packet.flags, 0xFF),
        ("stream id", packet.stream_id, 0xFF),
        ("sequence", packet.sequence, 0xFFFFFFFF),
        ("sample timestamp", packet.sample_timestamp, 0xFFFFFFFF),
    ):
        _check(0 <= value <= maximum, f"invalid audio {name}")
    capacity = min(255, maximum_packet_length - AUDIO_HEADER_LENGTH)
    _check(capacity > 0, "packet length cannot hold audio header")
    body = packet.payload + packet.authentication_tag
    count = max(1, (len(body) + capacity - 1) // capacity)
    _check(count <= MAX_FRAGMENT_COUNT, "too many audio fragments")
    result = []
    for index in range(count):
        lower = index * capacity
        upper = min(len(body), lower + capacity)
        chunk = body[lower:upper]
        header = bytearray(AUDIO_HEADER_LENGTH)
        header[0] = 0xA5
        header[1] = 0x5A
        header[2] = VERSION
        header[3] = TYPE_AUDIO
        header[4] = packet.flags
        header[5] = packet.codec
        header[6] = packet.stream_id
        struct.pack_into(">I", header, 7, packet.sequence)
        struct.pack_into(">I", header, 11, packet.sample_timestamp)
        header[15] = index
        header[16] = count
        header[17] = len(chunk)
        result.append(bytes(header) + chunk)
    return result


@dataclass(frozen=True)
class AudioHeader:
    flags: int
    codec: int
    stream_id: int
    sequence: int
    sample_timestamp: int
    fragment_index: int
    fragment_count: int
    fragment_length: int


def decode_audio_header(data: bytes) -> tuple[AudioHeader, bytes]:
    _check(len(data) >= AUDIO_HEADER_LENGTH, "audio packet too small")
    _check(data[0] == 0xA5 and data[1] == 0x5A, "invalid audio magic")
    _check(data[2] == VERSION, "unsupported audio version")
    _check(data[3] == TYPE_AUDIO, "invalid audio type")
    _check(data[5] == CODEC_G711_MULAW, "unsupported audio codec")
    count = data[16]
    index = data[15]
    length = data[17]
    _check(0 < count <= MAX_FRAGMENT_COUNT and index < count, "invalid audio fragment")
    _check(len(data) == AUDIO_HEADER_LENGTH + length, "invalid audio length")
    header = AudioHeader(
        flags=data[4],
        codec=data[5],
        stream_id=data[6],
        sequence=struct.unpack_from(">I", data, 7)[0],
        sample_timestamp=struct.unpack_from(">I", data, 11)[0],
        fragment_index=index,
        fragment_count=count,
        fragment_length=length,
    )
    return header, data[AUDIO_HEADER_LENGTH:]


class AudioReassembler:
    """Reassembles audio fragments into an encrypted G.711 AudioPacket."""

    def __init__(self, lifetime_seconds: float = 0.5):
        self.lifetime = lifetime_seconds
        self._partials: dict[tuple[int, int, int], dict] = {}

    def _expire(self, now: float) -> None:
        cutoff = now - self.lifetime
        self._partials = {
            key: value
            for key, value in self._partials.items()
            if value["first_seen"] >= cutoff
        }

    def append(self, data: bytes, now: float | None = None) -> AudioPacket | None:
        now = time.monotonic() if now is None else now
        self._expire(now)
        header, chunk = decode_audio_header(data)
        key = (header.stream_id, header.sequence, header.sample_timestamp)
        partial = self._partials.get(key)
        if partial is None:
            partial = {
                "first_seen": now,
                "header": header,
                "count": header.fragment_count,
                "fragments": {},
            }
            self._partials[key] = partial
        stored = partial["header"]
        _check(
            stored.flags == header.flags
            and stored.codec == header.codec
            and stored.fragment_count == header.fragment_count,
            "inconsistent audio fragments",
        )
        partial["fragments"][header.fragment_index] = chunk
        if len(partial["fragments"]) != partial["count"]:
            return None
        body = bytearray()
        for part in range(partial["count"]):
            value = partial["fragments"].get(part)
            if value is None:
                return None
            body.extend(value)
        self._partials.pop(key, None)
        _check(len(body) >= AUTH_TAG_LENGTH, "audio packet too short")
        payload = bytes(body[:-AUTH_TAG_LENGTH])
        tag = bytes(body[-AUTH_TAG_LENGTH:])
        _check(len(payload) <= MAX_PAYLOAD_LENGTH, "audio payload too large")
        return AudioPacket(
            flags=stored.flags,
            codec=stored.codec,
            stream_id=stored.stream_id,
            sequence=stored.sequence,
            sample_timestamp=stored.sample_timestamp,
            payload=payload,
            authentication_tag=tag,
        )


def linear_to_mulaw(sample: int) -> int:
    """G.711 mu-law encode a signed 16-bit PCM sample (Java-compatible)."""
    bias = 0x84
    sign = (sample >> 8) & 0x80
    if sign:
        sample = -sample
    sample = min(32635, sample) + bias
    exponent = 7
    mask = 0x4000
    while exponent > 0 and not (sample & mask):
        mask >>= 1
        exponent -= 1
    mantissa = (sample >> (exponent + 3)) & 0x0F
    return ~(sign | (exponent << 4) | mantissa) & 0xFF


def mulaw_to_linear(value: int) -> int:
    mu = (~value) & 0xFF
    sign = mu & 0x80
    exponent = (mu >> 4) & 0x07
    mantissa = mu & 0x0F
    sample = ((mantissa << 3) + 0x84) << exponent
    sample -= 0x84
    return sample if not sign else -sample


def encode_mulaw(pcm: bytes) -> bytes:
    _check(len(pcm) % 2 == 0, "PCM16 LE bytes are required")
    samples = struct.unpack("<%dh" % (len(pcm) // 2), pcm)
    return bytes(linear_to_mulaw(sample) for sample in samples)


def decode_mulaw(encoded: bytes) -> bytes:
    samples = [mulaw_to_linear(value) for value in encoded]
    return struct.pack("<%dh" % len(samples), *samples)
