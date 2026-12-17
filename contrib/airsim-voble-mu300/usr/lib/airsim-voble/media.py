"""Encrypted G.711 media bridge between AirSIM VoBLE and the local PCM port."""
from __future__ import annotations

import asyncio
import logging
import queue
import threading
import time

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from protocol import (
    CODEC_G711_MULAW,
    FLAG_DISCONTINUITY,
    AudioPacket,
    AudioReassembler,
    decode_mulaw,
    encode_audio_fragments,
    encode_mulaw,
)

LOGGER = logging.getLogger("airsim-voble")
AUTH_TAG_LENGTH = 16


def _direction_byte(uplink: bool) -> int:
    return 1 if uplink else 2


def _nonce(uplink: bool, stream_id: int, sequence: int, timestamp: int) -> bytes:
    return (
        bytes((_direction_byte(uplink), stream_id & 0xFF, 0, 0))
        + (timestamp & 0xFFFFFFFF).to_bytes(4, "big")
        + (sequence & 0xFFFFFFFF).to_bytes(4, "big")
    )


def _aad(uplink: bool, stream_id: int, sequence: int, timestamp: int) -> bytes:
    return (
        bytes((_direction_byte(uplink), CODEC_G711_MULAW, stream_id & 0xFF))
        + (sequence & 0xFFFFFFFF).to_bytes(4, "big")
        + (timestamp & 0xFFFFFFFF).to_bytes(4, "big")
    )


def seal_audio(
    plaintext: bytes,
    key: bytes,
    *,
    uplink: bool,
    stream_id: int,
    sequence: int,
    timestamp: int,
) -> tuple[bytes, bytes]:
    aes = AESGCM(key)
    combined = aes.encrypt(
        _nonce(uplink, stream_id, sequence, timestamp),
        plaintext,
        _aad(uplink, stream_id, sequence, timestamp),
    )
    return combined[:-AUTH_TAG_LENGTH], combined[-AUTH_TAG_LENGTH:]


def open_audio(
    payload: bytes,
    tag: bytes,
    key: bytes,
    *,
    uplink: bool,
    stream_id: int,
    sequence: int,
    timestamp: int,
) -> bytes:
    return AESGCM(key).decrypt(
        _nonce(uplink, stream_id, sequence, timestamp),
        payload + tag,
        _aad(uplink, stream_id, sequence, timestamp),
    )


class MediaSession:
    """One call-scoped VoBLE audio session backed by the local PCM port."""

    def __init__(
        self,
        *,
        call_id: str,
        generation: int,
        media_key: bytes,
        pcm_opener,
        notify_audio,
        loop: asyncio.AbstractEventLoop,
        maximum_packet_length,
        on_failure=None,
    ):
        if len(media_key) != 32:
            raise ValueError("invalid media key")
        self.call_id = call_id
        self.generation = generation
        self.media_key = bytes(media_key)
        self.pcm_opener = pcm_opener
        self.notify_audio = notify_audio
        self.loop = loop
        self.maximum_packet_length = maximum_packet_length
        self.on_failure = on_failure
        self._failure_lock = threading.Lock()
        self._failure_notified = False
        self.bridge = None
        self._running = threading.Event()
        self._uplink_queue: queue.Queue[bytes | None] = queue.Queue(maxsize=64)
        self._uplink = AudioReassembler()
        self._uplink_sequences: dict[int, int] = {}
        self._downlink_thread: threading.Thread | None = None
        self._uplink_thread: threading.Thread | None = None
        self._error = ""
        self._aes = AESGCM(self.media_key)

    def open(self) -> None:
        if self.bridge is not None:
            return
        self.bridge = self.pcm_opener()
        if not self.bridge.ready:
            raise RuntimeError("PCM bridge is not ready")

    def start(self) -> None:
        if self._running.is_set():
            return
        if self.bridge is None:
            raise RuntimeError("PCM bridge is not open")
        self._running.set()
        self._downlink_thread = threading.Thread(
            target=self._downlink_loop, name="airsim-voble-downlink", daemon=True
        )
        self._uplink_thread = threading.Thread(
            target=self._uplink_loop, name="airsim-voble-uplink", daemon=True
        )
        self._downlink_thread.start()
        self._uplink_thread.start()

    def _signal_failure(self, error: Exception) -> None:
        with self._failure_lock:
            if self._failure_notified:
                return
            self._failure_notified = True
            self._error = str(error)
        LOGGER.info("VoBLE media failure: %s", error)
        if self.on_failure is not None:
            try:
                self.loop.call_soon_threadsafe(self.on_failure, self)
            except RuntimeError:
                pass

    def stop(self) -> None:
        self._running.clear()
        self._failure_notified = True
        bridge = self.bridge
        self.bridge = None
        if bridge is not None:
            try:
                bridge.close()
            except Exception:
                pass
        try:
            self._uplink_queue.put_nowait(None)
        except queue.Full:
            pass
        for thread in (self._downlink_thread, self._uplink_thread):
            if thread is not None and thread is not threading.current_thread():
                thread.join(timeout=1.5)
        self._downlink_thread = None
        self._uplink_thread = None

    def _downlink_loop(self) -> None:
        sequence = 0
        timestamp = 0
        discontinuity = False
        bridge = self.bridge
        try:
            while self._running.is_set() and bridge is not None:
                pcm = bridge.read_frame()
                compressed = encode_mulaw(pcm)
                payload, tag = seal_audio(
                    compressed,
                    self.media_key,
                    uplink=False,
                    stream_id=1,
                    sequence=sequence & 0xFFFFFFFF,
                    timestamp=timestamp & 0xFFFFFFFF,
                )
                packet = AudioPacket(
                    flags=FLAG_DISCONTINUITY if discontinuity else 0,
                    codec=CODEC_G711_MULAW,
                    stream_id=1,
                    sequence=sequence & 0xFFFFFFFF,
                    sample_timestamp=timestamp & 0xFFFFFFFF,
                    payload=payload,
                    authentication_tag=tag,
                )
                fragments = encode_audio_fragments(packet, self.maximum_packet_length())
                self.loop.call_soon_threadsafe(self.notify_audio, fragments)
                sequence += 1
                timestamp += 160
        except Exception as error:
            if self._running.is_set():
                self._signal_failure(error)
        finally:
            self._running.clear()
            if bridge is not None:
                try:
                    bridge.close()
                except Exception:
                    pass

    def _uplink_loop(self) -> None:
        bridge = self.bridge
        if bridge is None:
            return
        while True:
            try:
                frame = self._uplink_queue.get(timeout=0.25)
            except queue.Empty:
                if not self._running.is_set():
                    return
                continue
            if frame is None:
                return
            try:
                bridge.write(frame)
            except Exception as error:
                if self._running.is_set():
                    self._signal_failure(error)
                self._running.clear()
                return

    def on_uplink_fragment(self, fragment: bytes) -> None:
        if not self._running.is_set():
            return
        try:
            packet = self._uplink.append(fragment)
            if packet is None:
                return
            if packet.codec != CODEC_G711_MULAW:
                return
            previous = self._uplink_sequences.get(packet.stream_id)
            if previous is not None and (
                ((packet.sequence - previous) & 0xFFFFFFFF) == 0
                or ((packet.sequence - previous) & 0xFFFFFFFF) > 0x80000000
            ):
                return
            compressed = open_audio(
                packet.payload,
                packet.authentication_tag,
                self.media_key,
                uplink=True,
                stream_id=packet.stream_id,
                sequence=packet.sequence,
                timestamp=packet.sample_timestamp,
            )
            pcm = decode_mulaw(compressed)
            if len(pcm) != 320:
                return
            self._uplink_sequences[packet.stream_id] = packet.sequence
            try:
                self._uplink_queue.put_nowait(pcm)
            except queue.Full:
                pass
        except Exception as error:
            LOGGER.debug("VoBLE uplink frame rejected: %s", error)

    @property
    def running(self) -> bool:
        return self._running.is_set()


class MCMediaSessionForTests:
    """Small helper used by unit tests without opening a PCM socket."""

    @staticmethod
    def encrypt_frame(pcm: bytes, key: bytes, sequence: int, timestamp: int) -> AudioPacket:
        payload, tag = seal_audio(
            encode_mulaw(pcm),
            key,
            uplink=False,
            stream_id=1,
            sequence=sequence,
            timestamp=timestamp,
        )
        return AudioPacket(0, 1, 1, sequence, timestamp, payload, tag)
