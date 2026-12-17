#!/usr/bin/python3
"""U30 AirSIM VoBLE gateway: BLE GATT, authenticated control, calls and media."""
from __future__ import annotations

import asyncio
from collections import OrderedDict
from dataclasses import dataclass, field
import json
import logging
import os
from pathlib import Path
import signal
import time

from airsim_api import AirsimError, AirsimLocal
from gatt import VobleGatt
from media import MediaSession
from pairing import authentication_message, authentication_tag, derive_session_keys, random_bytes
from pairing_manager import PairingError, PairingManager
from protocol import ControlEnvelope, MessageReassembler, ProtocolError, decode_control, encode_control
from wire import b64url_decode

LOGGER = logging.getLogger("airsim-voble")
AIRSIM_AGENT_ID_PATH = Path("/mnt/mu300-disk/extra/airsim/data/agent-id")
PAIRING_STORE = Path("/etc/airsim-voble/pairings.json")
CALL_GENERATION_FILE = Path("/etc/airsim-voble/call-generation")
SAS_FILE = Path("/run/airsim-voble-sas")
STATUS_FILE = Path("/run/airsim-voble-status.json")
BATTERY_CAPACITY = Path("/sys/class/power_supply/sc27xx-fgu/capacity")
BATTERY_STATUS = Path("/sys/class/power_supply/sc27xx-fgu/status")
CALL_ACTIONS = {"dial", "answer", "reject", "end", "dtmf", "start_media", "stop_media"}
CACHEABLE_ACTIONS = CALL_ACTIONS | {"device_info", "ping"}
HISTORY_LIMIT = 256
TERMINAL_LIMIT = 128


def compact_json(value) -> bytes:
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def read_agent_id() -> str:
    try:
        value = AIRSIM_AGENT_ID_PATH.read_text().strip()
        if value:
            return value
    except OSError:
        pass
    raise RuntimeError("AirSIM agent id is not available yet")


def read_battery() -> dict | None:
    try:
        percent = int(BATTERY_CAPACITY.read_text().strip())
    except (OSError, ValueError):
        return None
    try:
        charging = BATTERY_STATUS.read_text().strip().lower() == "charging"
    except OSError:
        charging = False
    return {
        "percent": max(0, min(100, percent)),
        "charging": charging,
        "observed_at_ms": int(time.time() * 1000),
    }


@dataclass
class ActionResult:
    success: bool
    code: str = "ok"
    detail: str = ""
    after_response: object | None = None


@dataclass
class CallContext:
    phone_call_id: str
    generation: int
    direction: str
    number: str
    local_call_id: str | None = None
    state: str = ""
    sent_state: str | None = None
    history_ids: set[str] = field(default_factory=set)
    seen_active: bool = False
    ending: bool = False
    hangup_sent: bool = False


class VobleService:
    def __init__(self):
        self.identity = read_agent_id()
        self.pairing = PairingManager(PAIRING_STORE, self.identity)
        self.airsim = AirsimLocal()
        self.pairing_reassembler = MessageReassembler()
        self.control_reassembler = MessageReassembler()
        self.pairing_queue: asyncio.Queue[bytes] = asyncio.Queue()
        self.control_queue: asyncio.Queue[bytes] = asyncio.Queue()
        self.control_session_id: bytes | None = None
        self.call: CallContext | None = None
        self._call_lock = asyncio.Lock()
        self.media: MediaSession | None = None
        self.media_identity: tuple[str, int] | None = None
        self.call_generation = self._load_generation()
        self._last_health = None
        self.call_revision = 0
        self.ready = False
        self._workers: list[asyncio.Task] = []
        self._monitor_task: asyncio.Task | None = None
        self._results: OrderedDict[str, tuple[bool, str, str]] = OrderedDict()
        self._terminal_keys: OrderedDict[str, None] = OrderedDict()
        self._ignored_local_ids: OrderedDict[str, None] = OrderedDict()
        self._last_monitor_error = ""
        self.gatt = VobleGatt(
            on_pairing_write=self._on_pairing_write,
            on_control_write=self._on_control_write,
            on_audio_write=self._on_audio_write,
            on_diagnostics_read=self._diagnostics_value,
            on_control_notify=self._on_control_notify,
        )

    # ---- lifecycle ---------------------------------------------------
    async def start(self) -> None:
        self._spawn_worker("pairing", self._pairing_worker)
        self._spawn_worker("control", self._control_worker)
        try:
            await self.gatt.start()
        except Exception:
            await self._cancel_workers()
            raise
        self._monitor_task = asyncio.create_task(self._call_monitor(), name="airsim-voble-call-monitor")
        self._write_status()
        LOGGER.info("AirSIM VoBLE gateway started: identity=%s paired=%s", self.identity, self.pairing.has_pairing())

    def _spawn_worker(self, name: str, target) -> None:
        self._workers.append(asyncio.create_task(target(), name=f"airsim-voble-{name}"))

    async def _cancel_workers(self) -> None:
        for task in [*self._workers, *([self._monitor_task] if self._monitor_task else [])]:
            task.cancel()
        await asyncio.gather(
            *[task for task in [*self._workers, *([self._monitor_task] if self._monitor_task else [])] if task],
            return_exceptions=True,
        )
        self._workers = []
        self._monitor_task = None

    async def stop(self) -> None:
        await self._cancel_workers()
        await self._stop_media()
        self.gatt.close()

    # ---- GATT input --------------------------------------------------
    def _on_pairing_write(self, value: bytes, options: dict) -> None:
        try:
            message = self.pairing_reassembler.append(value)
        except ProtocolError as error:
            LOGGER.info("VoBLE pairing fragment rejected: %s", error)
            return
        if message is None:
            return
        if message.type != 1:
            LOGGER.info("VoBLE pairing fragment had unexpected type %s", message.type)
            return
        self.pairing_queue.put_nowait(message.payload)

    def _on_control_write(self, value: bytes, options: dict) -> None:
        try:
            message = self.control_reassembler.append(value)
        except ProtocolError as error:
            LOGGER.info("VoBLE control fragment rejected: %s", error)
            return
        if message is None:
            return
        if message.type != 2:
            LOGGER.info("VoBLE control fragment had unexpected type %s", message.type)
            return
        self.control_queue.put_nowait(message.payload)

    def _on_audio_write(self, value: bytes, options: dict) -> None:
        media = self.media
        if media is not None and media.running:
            media.on_uplink_fragment(value)

    def _on_control_notify(self, subscribed: bool) -> None:
        if not subscribed:
            asyncio.create_task(self._control_disconnected(), name="airsim-voble-control-disconnected")

    async def _control_disconnected(self) -> None:
        self.control_session_id = None
        await self._stop_media()
        self._write_status()
        LOGGER.info("VoBLE control channel disconnected; media released")

    # ---- workers -----------------------------------------------------
    async def _pairing_worker(self) -> None:
        while True:
            payload = await self.pairing_queue.get()
            try:
                await self._handle_pairing_message(payload)
            except Exception:
                LOGGER.exception("VoBLE pairing handler error")
            finally:
                self.pairing_queue.task_done()

    async def _control_worker(self) -> None:
        while True:
            payload = await self.control_queue.get()
            try:
                await self._handle_control_message(payload)
            except asyncio.CancelledError:
                raise
            except Exception:
                LOGGER.exception("VoBLE control handler error")
            finally:
                self.control_queue.task_done()

    # ---- pairing -----------------------------------------------------
    async def _send_pairing(self, payload: dict) -> bool:
        return await self.gatt.send_message("pairing", compact_json(payload))

    async def _share_sas(self, sas: str) -> None:
        try:
            SAS_FILE.write_text(sas + "\n")
            SAS_FILE.chmod(0o600)
        except OSError:
            pass
        LOGGER.info("VoBLE pairing code: %s (confirm in AirSIM)", sas)
        self._write_status(sas=sas)

    async def _handle_pairing_message(self, payload: bytes) -> None:
        try:
            request = json.loads(payload.decode("utf-8"))
            operation = request.get("op")
            if operation == "begin":
                response = self.pairing.begin()
                LOGGER.info("VoBLE pairing begin challenge_id=%s", response.get("challenge_id"))
                await self._send_pairing(response)
            elif operation == "prepare":
                challenge_id = request["challenge_id"]
                iphone_public = b64url_decode(request["iphone_public"])
                iphone_nonce = b64url_decode(request["iphone_nonce"])
                material = self.pairing.preview(challenge_id, iphone_public, iphone_nonce)
                await self._share_sas(material.sas)
                await self._send_pairing({"version": 1, "op": "prepare", "sas": material.sas})
            elif operation == "confirm":
                challenge_id = request["challenge_id"]
                iphone_public = b64url_decode(request["iphone_public"])
                iphone_nonce = b64url_decode(request["iphone_nonce"])
                if "reconnect_tag" in request:
                    reconnect = b64url_decode(request["reconnect_tag"])
                    material = self.pairing.confirm_reconnect(
                        challenge_id, iphone_public, iphone_nonce, reconnect
                    )
                    LOGGER.info("VoBLE reconnect confirmed")
                else:
                    material = self.pairing.confirm(
                        challenge_id, iphone_public, iphone_nonce, request.get("sas", "")
                    )
                    LOGGER.info("VoBLE new pairing confirmed")
                self.ready = True
                self.control_session_id = None
                self._clear_sas()
                response = self.pairing.ready_payload(challenge_id, material)
                await self._send_pairing(response)
                self._write_status()
                LOGGER.info("VoBLE pairing ready; identity=%s", self.identity)
            else:
                raise PairingError("unsupported pairing operation")
        except PairingError as error:
            LOGGER.info("VoBLE pairing failed: %s", error)
            await self._send_pairing({"version": 1, "ok": False, "error": str(error)})
        except Exception:
            LOGGER.exception("VoBLE pairing error")
            await self._send_pairing({"version": 1, "ok": False, "error": "invalid pairing request"})

    # ---- authenticated control --------------------------------------
    async def _handle_control_message(self, payload: bytes) -> None:
        try:
            envelope = decode_control(payload)
            body, keys = self.pairing.authenticate_control(envelope)
        except (PairingError, ProtocolError) as error:
            LOGGER.info("VoBLE control rejected: %s", error)
            return
        except Exception:
            LOGGER.exception("VoBLE control authentication error")
            return

        # The iPhone generates the session id after pairing.  Events use the
        # latest authenticated session id, including the one carried by
        # device_info (the first request after pairing).
        previous_session = self.control_session_id
        self.control_session_id = envelope.session_id
        if previous_session != envelope.session_id and self.call is not None:
            self.call.sent_state = None
        request_id = body.get("request_id")
        action = envelope.command
        LOGGER.info(
            "VoBLE control action=%s call_generation=%s", action, envelope.generation
        )
        if not isinstance(request_id, str) or not request_id:
            action = ""
            result = ActionResult(False, "invalid_request", "request_id is required")
        elif action in CACHEABLE_ACTIONS and request_id in self._results:
            success, code, detail = self._results[request_id]
            result = ActionResult(success, code, detail)
        else:
            result = await self._execute_action(envelope, body, request_id)
            if action in CACHEABLE_ACTIONS:
                self._results[request_id] = (result.success, result.code, result.detail)
                while len(self._results) > HISTORY_LIMIT:
                    self._results.popitem(last=False)

        try:
            response = self._control_response(envelope, keys, body, result)
            sent = await self.gatt.send_message("control_tx", response)
            if result.after_response is not None and sent:
                await result.after_response()
            elif result.after_response is not None and action == "start_media":
                await self._stop_media()
        except Exception:
            LOGGER.exception("VoBLE control response failed")

    async def _execute_action(self, envelope: ControlEnvelope, body: dict, request_id: str) -> ActionResult:
        action = envelope.command
        call_id = envelope.call_id
        generation = envelope.generation
        number = str(body.get("number") or "")
        if action == "device_info":
            try:
                detail = json.dumps(await asyncio.to_thread(self._device_info))
                return ActionResult(True, "ok", detail)
            except Exception as error:
                LOGGER.exception("device_info failed: %s", error)
                return ActionResult(False, "metadata_unavailable", str(error))
        if action == "ping":
            return ActionResult(True, "ok", "ready")
        if action == "dial":
            return await self._dial(call_id, generation, number, request_id)
        if action == "answer":
            return await self._answer(call_id, generation)
        if action == "reject":
            return await self._reject(call_id, generation)
        if action == "end":
            return await self._end(call_id, generation)
        if action == "dtmf":
            return await self._dtmf(call_id, generation, number)
        if action == "start_media":
            return await self._start_media(call_id, generation, envelope)
        if action == "stop_media":
            return await self._stop_media_command(call_id, generation)
        if action == "unpair":
            return ActionResult(True, "ok", "unpaired", after_response=self._unpair_after_response)
        return ActionResult(False, "unsupported", "command not implemented yet")

    # ---- control response/crypto ------------------------------------
    def _signed_control(
        self,
        command: str,
        call_id: str,
        generation: int,
        session_id: bytes,
        body: dict,
        *,
        timestamp_ms: int | None = None,
        keys=None,
    ) -> bytes:
        if timestamp_ms is None:
            timestamp_ms = int(time.time() * 1000)
        body = dict(body)
        body["timestamp_ms"] = timestamp_ms
        pairing_key = self.pairing.pairing_key()
        if pairing_key is None:
            raise PairingError("peer is not paired")
        if keys is None:
            keys = derive_session_keys(pairing_key, session_id, call_id, generation)
        ciphertext = compact_json(body)
        nonce = random_bytes(12)
        unsigned = ControlEnvelope(
            command, call_id, generation, session_id, nonce, ciphertext, b"\x00" * 16
        )
        prefix = encode_control(unsigned)[:-16]
        tag = authentication_tag(
            authentication_message(nonce, timestamp_ms, prefix), keys.control
        )
        return encode_control(
            ControlEnvelope(command, call_id, generation, session_id, nonce, ciphertext, tag)
        )

    def _control_response(
        self,
        request: ControlEnvelope,
        keys,
        body: dict,
        result: ActionResult,
    ) -> bytes:
        return self._signed_control(
            "response",
            request.call_id,
            request.generation,
            request.session_id,
            {
                "request_id": body.get("request_id", ""),
                "ok": result.success,
                "code": result.code,
                "detail": result.detail,
            },
            keys=keys,
        )

    async def _send_call_state(self, ctx: CallContext, state: str) -> bool:
        session_id = self.control_session_id
        if session_id is None or not self.gatt.by_name["control_tx"].notifying:
            return False
        try:
            body = {
                "direction": ctx.direction,
                "state": state,
                "number": ctx.number,
            }
            envelope = self._signed_control(
                "call_state",
                ctx.phone_call_id,
                ctx.generation,
                session_id,
                body,
            )
            sent = await self.gatt.send_message("control_tx", envelope)
            if sent:
                LOGGER.info(
                    "VoBLE call_state state=%s generation=%s local=%s",
                    state,
                    ctx.generation,
                    ctx.local_call_id or "-",
                )
            return sent
        except Exception as error:
            LOGGER.info("VoBLE call_state failed: %s", error)
            return False

    # ---- pairing readiness ------------------------------------------
    def _control_ready(self) -> bool:
        return (
            self.control_session_id is not None
            and self.pairing.pairing_key() is not None
            and self.gatt.by_name["control_tx"].notifying
        )

    # ---- call generation/state --------------------------------------
    def _load_generation(self) -> int:
        try:
            value = int(CALL_GENERATION_FILE.read_text().strip())
            return max(0, min(value, 0x7FFFFFFFFFFFFFFF))
        except (OSError, ValueError):
            return 0

    def _store_generation(self) -> None:
        try:
            CALL_GENERATION_FILE.parent.mkdir(parents=True, exist_ok=True)
            temp = CALL_GENERATION_FILE.with_suffix(".tmp")
            temp.write_text(str(self.call_generation) + "\n")
            os.chmod(temp, 0o600)
            os.replace(temp, CALL_GENERATION_FILE)
        except OSError:
            pass

    def _next_generation(self) -> int:
        self.call_generation += 1
        self._store_generation()
        return self.call_generation

    def _set_generation_floor(self, generation: int) -> None:
        if generation > self.call_generation:
            self.call_generation = generation
            self._store_generation()

    def _terminal(self, call_id: str, generation: int) -> bool:
        return f"{call_id}:{generation}" in self._terminal_keys

    def _remember_terminal(self, call_id: str, generation: int) -> None:
        self._terminal_keys[f"{call_id}:{generation}"] = None
        while len(self._terminal_keys) > TERMINAL_LIMIT:
            self._terminal_keys.popitem(last=False)

    def _remember_ignored_local(self, local_id: str | None) -> None:
        if not local_id:
            return
        self._ignored_local_ids[local_id] = None
        while len(self._ignored_local_ids) > 32:
            self._ignored_local_ids.popitem(last=False)

    def _current(self, call_id: str, generation: int) -> CallContext | None:
        ctx = self.call
        if ctx is None or ctx.phone_call_id != call_id or ctx.generation != generation:
            return None
        return ctx

    async def _resolve_local_call_id(self, ctx: CallContext) -> str | None:
        if ctx.local_call_id:
            return ctx.local_call_id
        try:
            status = await asyncio.to_thread(self.airsim.calls_status)
        except AirsimError:
            return None
        active = status.get("active")
        if not isinstance(active, dict):
            return None
        local_id = active.get("id")
        if not isinstance(local_id, str) or not local_id:
            return None
        direction = active.get("direction")
        if ctx.direction and direction and direction != ctx.direction:
            return None
        ctx.local_call_id = local_id
        ctx.seen_active = True
        return local_id

    # ---- outgoing call commands --------------------------------------
    async def _dial(self, call_id: str, generation: int, number: str, request_id: str) -> ActionResult:
        if not call_id:
            return ActionResult(False, "invalid_request", "call id is required")
        async with self._call_lock:
            if self.call is not None:
                return ActionResult(False, "call_in_progress", "another call is already active")
            if generation <= 0 or generation <= self.call_generation:
                return ActionResult(False, "stale_generation", "")
            try:
                status = await asyncio.to_thread(self.airsim.calls_status)
            except AirsimError as error:
                return ActionResult(False, "gateway_failed", str(error))
            if status.get("active"):
                return ActionResult(False, "call_in_progress", "another call is already active")
            history_ids = {
                item.get("id")
                for item in (status.get("history") or [])
                if isinstance(item, dict) and isinstance(item.get("id"), str)
            }
            ctx = CallContext(
                phone_call_id=call_id,
                generation=generation,
                direction="outgoing",
                number=number,
                state="dialing",
                history_ids=history_ids,
            )
            # Reserve the call while holding the call lock.  The monitor may
            # not install an incoming call between the status check and this
            # assignment.
            self.call = ctx
            self._set_generation_floor(generation)
        try:
            await asyncio.to_thread(
                self.airsim.dial, number, "voble-" + (request_id[:24] or os.urandom(8).hex())
            )
            LOGGER.info("VoBLE dial accepted generation=%s", generation)
            return ActionResult(True, "ok", "dialing")
        except AirsimError as error:
            async with self._call_lock:
                if self.call is ctx:
                    self.call = None
            return ActionResult(False, "gateway_failed", str(error))

    async def _answer(self, call_id: str, generation: int) -> ActionResult:
        ctx = self._current(call_id, generation)
        if ctx is None:
            return ActionResult(False, "call_mismatch", "")
        if ctx.ending:
            return ActionResult(False, "call_mismatch", "")
        local_id = await self._resolve_local_call_id(ctx)
        if not local_id:
            return ActionResult(False, "call_mismatch", "")
        try:
            await asyncio.to_thread(self.airsim.answer, local_id)
            return ActionResult(True, "ok", "answered")
        except AirsimError as error:
            return ActionResult(False, "gateway_failed", str(error))

    async def _reject(self, call_id: str, generation: int) -> ActionResult:
        if self._terminal(call_id, generation):
            return ActionResult(True, "ok", "already_ended")
        ctx = self._current(call_id, generation)
        if ctx is None:
            return ActionResult(False, "call_mismatch", "")
        local_id = await self._resolve_local_call_id(ctx)
        if not local_id:
            return ActionResult(False, "call_mismatch", "")
        try:
            await asyncio.to_thread(self.airsim.reject, local_id)
            ctx.ending = True
            ctx.hangup_sent = True
            return ActionResult(True, "ok", "rejected")
        except AirsimError as error:
            return ActionResult(False, "gateway_failed", str(error))

    async def _end(self, call_id: str, generation: int) -> ActionResult:
        if self._terminal(call_id, generation):
            return ActionResult(True, "ok", "already_ended")
        ctx = self._current(call_id, generation)
        if ctx is None:
            return ActionResult(False, "call_mismatch", "")
        local_id = await self._resolve_local_call_id(ctx)
        if not local_id:
            # The dial command may have been accepted before the baseband
            # publishes the active call.  Remember the hangup intent and let
            # the monitor hang up as soon as that call appears.
            if ctx.direction == "outgoing":
                ctx.ending = True
                return ActionResult(True, "ok", "ending")
            return ActionResult(False, "call_mismatch", "")
        try:
            await asyncio.to_thread(self.airsim.hangup, local_id)
            ctx.ending = True
            ctx.hangup_sent = True
            return ActionResult(True, "ok", "ended")
        except AirsimError as error:
            return ActionResult(False, "gateway_failed", str(error))

    async def _dtmf(self, call_id: str, generation: int, digit: str) -> ActionResult:
        ctx = self._current(call_id, generation)
        if ctx is None:
            return ActionResult(False, "call_mismatch", "")
        if len(digit) != 1 or digit not in "0123456789*#":
            return ActionResult(False, "invalid_request", "invalid DTMF digit")
        local_id = await self._resolve_local_call_id(ctx)
        if not local_id:
            return ActionResult(False, "call_mismatch", "")
        try:
            await asyncio.to_thread(self.airsim.dtmf, local_id, digit)
            return ActionResult(True, "ok", "sent")
        except AirsimError as error:
            return ActionResult(False, "gateway_failed", str(error))

    # ---- media -------------------------------------------------------
    async def _start_media(
        self, call_id: str, generation: int, envelope: ControlEnvelope
    ) -> ActionResult:
        ctx = self._current(call_id, generation)
        if ctx is None:
            return ActionResult(False, "call_mismatch", "")
        if self.media is not None and self.media_identity == (call_id, generation) and self.media.running:
            return ActionResult(True, "ok", "media_ready")
        if self.media is not None:
            await self._stop_media()
        if self.gatt.packet_length < 21:
            return ActionResult(False, "mtu_too_small", "BLE MTU has not been negotiated")
        local_id = await self._resolve_local_call_id(ctx)
        if not local_id:
            return ActionResult(False, "call_mismatch", "")
        pairing_key = self.pairing.pairing_key()
        if pairing_key is None:
            return ActionResult(False, "authentication_failed", "")
        try:
            media_key = derive_session_keys(
                pairing_key, envelope.session_id, call_id, generation
            ).media
        except Exception as error:
            return ActionResult(False, "invalid_request", str(error))
        media = MediaSession(
            call_id=call_id,
            generation=generation,
            media_key=media_key,
            pcm_opener=lambda: self.airsim.open_pcm(timeout=6.0),
            notify_audio=self.gatt.notify_audio,
            loop=asyncio.get_running_loop(),
            maximum_packet_length=lambda: self.gatt.packet_length,
            on_failure=self._on_media_failure,
        )
        try:
            await asyncio.to_thread(media.open)
        except Exception as error:
            LOGGER.info("VoBLE PCM open failed: %s", error)
            try:
                media.stop()
            except Exception:
                pass
            return ActionResult(False, "pcm_unavailable", str(error))
        async with self._call_lock:
            still_current = self.call is ctx
            if still_current:
                self.media = media
                self.media_identity = (call_id, generation)
        if not still_current:
            try:
                media.stop()
            except Exception:
                pass
            return ActionResult(False, "call_mismatch", "")
        LOGGER.info("VoBLE media ready call_generation=%s", generation)
        return ActionResult(True, "ok", "media_ready", after_response=lambda: self._media_after_response(media))

    async def _media_after_response(self, media: MediaSession) -> None:
        await asyncio.sleep(0.1)
        ctx = self.call
        if ctx is None or self.media is not media:
            return
        if self.media_identity != (ctx.phone_call_id, ctx.generation):
            return
        try:
            media.start()
        except Exception as error:
            LOGGER.info("VoBLE media start failed: %s", error)
            await self._stop_media()

    async def _stop_media(self) -> None:
        media = self.media
        self.media = None
        self.media_identity = None
        if media is not None:
            await asyncio.to_thread(media.stop)

    def _on_media_failure(self, media: MediaSession) -> None:
        if self.media is media:
            asyncio.create_task(self._handle_media_failure(media), name="airsim-voble-media-failure")

    async def _handle_media_failure(self, media: MediaSession) -> None:
        if self.media is not media:
            return
        LOGGER.info("VoBLE media failed; ending the call to preserve state consistency")
        await self._stop_media()
        ctx = self.call
        if ctx is None:
            return
        if ctx.local_call_id:
            try:
                await asyncio.to_thread(self.airsim.hangup, ctx.local_call_id)
            except AirsimError:
                pass
        await self._finish_call(ctx)

    async def _stop_media_command(self, call_id: str, generation: int) -> ActionResult:
        ctx = self._current(call_id, generation)
        if ctx is None:
            return ActionResult(False, "call_mismatch", "")
        await self._stop_media()
        return ActionResult(True, "ok", "stopped")

    # ---- call monitor ------------------------------------------------
    def _map_state(self, state: str) -> str:
        if state == "alerting":
            return "dialing"
        return state

    def _history_record(self, history: list, local_id: str) -> dict | None:
        for record in history:
            if isinstance(record, dict) and record.get("id") == local_id:
                return record
        return None

    def _new_history_record(
        self, history: list, previous_ids: set[str], direction: str, number: str
    ) -> dict | None:
        for record in history:
            if not isinstance(record, dict):
                continue
            record_id = record.get("id")
            if not isinstance(record_id, str) or record_id in previous_ids:
                continue
            if record.get("direction") != direction:
                continue
            record_number = str(record.get("number") or "")
            if number and record_number and record_number != number:
                continue
            return record
        return None

    async def _finish_call(self, ctx: CallContext) -> None:
        async with self._call_lock:
            if self.call is not ctx:
                return
            self.call = None
            self._remember_terminal(ctx.phone_call_id, ctx.generation)
            self._remember_ignored_local(ctx.local_call_id)
        await self._stop_media()
        # The iPhone's reducer is authoritative only for its own active
        # generation, so every terminal transition carries the peer call ID.
        await self._send_call_state(ctx, "ended")
        self._write_status()
        LOGGER.info(
            "VoBLE call ended call_generation=%s local=%s",
            ctx.generation,
            ctx.local_call_id or "-",
        )

    async def _call_monitor(self) -> None:
        while True:
            try:
                status = await asyncio.to_thread(self.airsim.calls_events, self.call_revision, 1000)
                self.call_revision = int(status.get("revision", self.call_revision))
                await self._apply_call_snapshot(status)
                if self._last_monitor_error:
                    LOGGER.info("AirSIM call monitor recovered")
                    self._last_monitor_error = ""
            except asyncio.CancelledError:
                raise
            except Exception as error:
                message = str(error)
                if message != self._last_monitor_error:
                    LOGGER.info("AirSIM call monitor unavailable: %s", message)
                    self._last_monitor_error = message
                await asyncio.sleep(1.0)

    def _adoptable_context(self, active: dict | None) -> CallContext | None:
        if active is None or not self._control_ready():
            return None
        local_id = active.get("id")
        if not isinstance(local_id, str) or not local_id:
            return None
        if local_id in self._ignored_local_ids:
            return None
        state = self._map_state(str(active.get("state") or ""))
        direction = str(active.get("direction") or "")
        if state in ("incoming", "waiting"):
            if direction != "incoming":
                return None
        elif state in ("active", "held"):
            pass
        else:
            return None
        return CallContext(
            phone_call_id=local_id,
            generation=self._next_generation(),
            direction=direction,
            number=str(active.get("number") or ""),
            local_call_id=local_id,
            state=state,
            seen_active=True,
        )

    async def _apply_call_snapshot(self, status: dict) -> None:
        active = status.get("active")
        if not isinstance(active, dict):
            active = None
        history = status.get("history") or []
        if not isinstance(history, list):
            history = []

        if self.call is None:
            ctx = None
            async with self._call_lock:
                if self.call is None:
                    ctx = self._adoptable_context(active)
                    if ctx is not None:
                        self.call = ctx
            if ctx is not None:
                sent = await self._send_call_state(ctx, ctx.state)
                if sent:
                    ctx.sent_state = ctx.state
                    self._write_status()
                    LOGGER.info(
                        "VoBLE adopted local call local=%s direction=%s state=%s",
                        ctx.local_call_id,
                        ctx.direction,
                        ctx.state,
                    )
                else:
                    async with self._call_lock:
                        if self.call is ctx:
                            self.call = None
            return

        ctx = self.call
        local_id = ctx.local_call_id
        if local_id is None:
            if active is not None and isinstance(active.get("id"), str):
                active_direction = active.get("direction")
                active_number = str(active.get("number") or "")
                if active_direction == "outgoing" and (
                    not ctx.number or not active_number or active_number == ctx.number
                ):
                    local_id = active["id"]
                    ctx.local_call_id = local_id
                    ctx.seen_active = True
                    if active_number:
                        ctx.number = active_number
            if local_id is None:
                ended = self._new_history_record(history, ctx.history_ids, "outgoing", ctx.number)
                if ended is not None:
                    await self._finish_call(ctx)
                return

        if local_id in self._ignored_local_ids:
            await self._finish_call(ctx)
            return

        active_id = active.get("id") if active is not None else None
        if ctx.ending and not ctx.hangup_sent and active_id == local_id:
            ctx.hangup_sent = True
            try:
                await asyncio.to_thread(self.airsim.hangup, local_id)
            except AirsimError as error:
                ctx.hangup_sent = False
                LOGGER.info("VoBLE deferred hangup failed: %s", error)
        active_state = self._map_state(str(active.get("state") or "")) if active is not None else ""
        active_direction = active.get("direction") if active is not None else None

        if active_id == local_id:
            ctx.seen_active = True
            if active.get("number"):
                ctx.number = str(active["number"])
            if active_direction:
                ctx.direction = str(active_direction)
            if active_state:
                ctx.state = active_state
                if (
                    not ctx.ending
                    and active_state in ("incoming", "waiting", "active", "held")
                    and active_state != ctx.sent_state
                ):
                    if await self._send_call_state(ctx, active_state):
                        ctx.sent_state = active_state
            self._write_status()
            return

        # No matching active record: the local agent may not yet have
        # published the call (outgoing dial) or may have published its end.
        if active is not None and active_id != local_id:
            record = self._history_record(history, local_id)
            if record is not None or ctx.seen_active:
                await self._finish_call(ctx)
            return
        if ctx.seen_active:
            record = self._history_record(history, local_id)
            if record is not None or active is None:
                await self._finish_call(ctx)
        else:
            record = self._history_record(history, local_id)
            if record is not None:
                await self._finish_call(ctx)
        self._write_status()

    # ---- metadata/diagnostics ---------------------------------------
    def _device_info(self) -> dict:
        try:
            health = self.airsim.health()
            self._last_health = health
        except AirsimError:
            # Keep the authenticated BLE control channel alive across a local
            # AirSIM agent restart.  The iPhone refreshes device metadata
            # immediately after pairing; a failed response there used to
            # disconnect and then replay the pairing handshake.
            health = self._last_health or {}
        slots = []
        for slot in health.get("sim_slots") or []:
            if not isinstance(slot, dict):
                continue
            slots.append(
                {
                    "id": str(slot.get("id", "")),
                    "label": str(slot.get("label", "SIM")),
                    "number": slot.get("number") or "",
                    "default": bool(slot.get("default")),
                    "slot_index": slot.get("slot_index"),
                    "sub_id": slot.get("sub_id"),
                    "carrier_name": slot.get("carrier_name"),
                    "is_embedded": slot.get("is_embedded"),
                    "is_default_voice": slot.get("is_default_voice"),
                    "is_default_sms": slot.get("is_default_sms"),
                }
            )
        metadata = {
            "agent_id": self.identity,
            "device_name": "AirSIM MU300",
            "agent_kind": "mu300",
            "call_generation": self.call_generation,
            "phone_number": health.get("phone_number") or "",
            "sim_slots": slots,
        }
        battery = read_battery()
        if battery is not None:
            metadata["battery"] = battery
        return metadata

    def _diagnostics_value(self) -> bytes:
        return compact_json(
            {
                "state": "call" if self.call is not None else ("ready" if self.ready else "pairing"),
                "paired": self.pairing.has_pairing(),
                "mtu": self.gatt.remote_mtu,
                "media": bool(self.media is not None and self.media.running),
            }
        )

    def _clear_sas(self) -> None:
        try:
            SAS_FILE.unlink()
        except FileNotFoundError:
            pass

    def _write_status(self, sas: str | None = None) -> None:
        try:
            STATUS_FILE.write_text(
                json.dumps(
                    {
                        "identity": self.identity,
                        "paired": self.pairing.has_pairing(),
                        "ready": self.ready,
                        "mtu": self.gatt.remote_mtu,
                        "sas": sas,
                        "call_generation": self.call_generation,
                        "call": (
                            {
                                "phone_call_id": self.call.phone_call_id,
                                "local_call_id": self.call.local_call_id,
                                "generation": self.call.generation,
                                "state": self.call.state,
                                "direction": self.call.direction,
                            }
                            if self.call is not None
                            else None
                        ),
                        "media": bool(self.media is not None and self.media.running),
                        "updated_at_ms": int(time.time() * 1000),
                    }
                )
                + "\n"
            )
        except OSError:
            pass

    async def _unpair_after_response(self) -> None:
        await self._stop_media()
        self.call = None
        self.control_session_id = None
        self.ready = False
        self._clear_sas()
        self.pairing.revoke(self.identity)
        self._write_status()
        LOGGER.info("VoBLE pairing revoked by authenticated peer")


async def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    try:
        service = VobleService()
    except Exception as error:
        LOGGER.exception("cannot start AirSIM VoBLE gateway: %s", error)
        raise
    await service.start()
    stopping = asyncio.Event()

    def _stop(*_args):
        stopping.set()

    loop = asyncio.get_running_loop()
    for signum in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(signum, _stop)
        except NotImplementedError:
            pass
    await stopping.wait()
    await service.stop()


if __name__ == "__main__":
    asyncio.run(main())
