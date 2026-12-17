import asyncio
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path

try:
    import main as gateway_main
    HAVE_GATEWAY = True
except ImportError:  # dbus_fast is only required on the U30 device.
    HAVE_GATEWAY = False

if HAVE_GATEWAY:
    from pairing import (
        authentication_message,
        authentication_tag,
        derive_pairing,
        derive_session_keys,
        encode_transcript,
        generate_keypair,
    )
    from protocol import ControlEnvelope, decode_control, encode_control
    from airsim_api import AirsimError
    from wire import b64url_decode, b64url_encode


class FakeCharacteristic:
    def __init__(self, notifying=True):
        self.notifying = notifying


class FakeGatt:
    def __init__(self):
        self.sent = []
        self.pairing_sent = []
        self.by_name = {"control_tx": FakeCharacteristic(True)}
        self.packet_length = 182
        self.remote_mtu = 185

    async def send_message(self, kind, payload):
        if kind == "pairing":
            self.pairing_sent.append(payload)
            return True
        self.sent.append((kind, decode_control(payload)))
        return True

    def notify_audio(self, fragments):
        pass


class FakeAirsim:
    def __init__(self):
        self.active = None
        self.history = []
        self.calls = []
        self.health_data = {
            "sim_slots": [
                {
                    "id": "0",
                    "label": "MU300 当前 SIM",
                    "default": True,
                    "is_default_voice": True,
                    "is_default_sms": True,
                    "carrier_name": "test",
                }
            ],
            "phone_number": "",
        }

    def health(self):
        return dict(self.health_data)

    def calls_status(self):
        return {
            "active": self.active,
            "history": list(self.history),
            "revision": 1,
        }

    def dial(self, number, operation_id=""):
        self.calls.append(("dial", number))
        return {"dialing": True, "number": number}

    def answer(self, call_id):
        self.calls.append(("answer", call_id))
        return {"answered": True}

    def reject(self, call_id):
        self.calls.append(("reject", call_id))
        return {"rejected": True}

    def hangup(self, call_id):
        self.calls.append(("hangup", call_id))
        return {"hung_up": True}

    def dtmf(self, call_id, digit):
        self.calls.append(("dtmf", call_id, digit))
        return {"sent": True}

    def open_pcm(self, timeout=6.0):
        self.fake_bridge = FakePCMBridge()
        return self.fake_bridge


class FakePCMBridge:
    def __init__(self):
        self.ready = True
        self._event = threading.Event()
        self._frames = [b"\x01\x00" * 160]
        self.written = []
        self.closed = False

    def read_frame(self):
        if self._frames:
            return self._frames.pop(0)
        self._event.wait(2.0)
        raise EOFError("closed")

    def write(self, data):
        self.written.append(data)

    def close(self):
        self.closed = True
        self._event.set()


@unittest.skipUnless(HAVE_GATEWAY, "device-only gateway modules")
class CallFlowTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.original = {
            name: getattr(gateway_main, name)
            for name in ("PAIRING_STORE", "CALL_GENERATION_FILE", "SAS_FILE", "STATUS_FILE")
        }
        gateway_main.PAIRING_STORE = root / "pairings.json"
        gateway_main.CALL_GENERATION_FILE = root / "call-generation"
        gateway_main.SAS_FILE = root / "sas"
        gateway_main.STATUS_FILE = root / "status.json"
        self.original_read_agent_id = gateway_main.read_agent_id
        gateway_main.read_agent_id = lambda: "mu300-test-agent"
        self.service = gateway_main.VobleService()
        self.service.gatt = FakeGatt()
        self.service.airsim = FakeAirsim()
        self.session_id = b"\x03" * 16
        self.ipad_private, self.ipad_public = generate_keypair()
        self.ipad_nonce = b"\x44" * 32
        begin = self.service.pairing.begin()
        material = self.service.pairing.preview(
            begin["challenge_id"], self.ipad_public, self.ipad_nonce
        )
        self.material = self.service.pairing.confirm(
            begin["challenge_id"], self.ipad_public, self.ipad_nonce, material.sas
        )
        self.counter = 0

    async def asyncTearDown(self):
        for name, value in self.original.items():
            setattr(gateway_main, name, value)
        gateway_main.read_agent_id = self.original_read_agent_id
        self.temp.cleanup()

    def envelope(self, command, call_id="", generation=0, fields=None, session_id=None):
        self.counter += 1
        body = {
            "timestamp_ms": int(time.time() * 1000),
            "request_id": f"request-{self.counter}",
        }
        if fields:
            body.update(fields)
        session_id = session_id or self.session_id
        nonce = bytes([self.counter & 0xFF]) * 12
        ciphertext = json.dumps(body, separators=(",", ":")).encode()
        unsigned = ControlEnvelope(
            command, call_id, generation, session_id, nonce, ciphertext, b"\x00" * 16
        )
        prefix = encode_control(unsigned)[:-16]
        keys = derive_session_keys(self.material.pairing_key, session_id, call_id, generation)
        tag = authentication_tag(
            authentication_message(nonce, body["timestamp_ms"], prefix), keys.control
        )
        return encode_control(
            ControlEnvelope(command, call_id, generation, session_id, nonce, ciphertext, tag)
        )

    def events(self):
        return [
            envelope
            for kind, envelope in self.service.gatt.sent
            if envelope.command == "call_state"
        ]

    def responses(self):
        return [
            envelope
            for kind, envelope in self.service.gatt.sent
            if envelope.command == "response"
        ]

    async def test_pairing_json_uses_ios_urlsafe_unpadded_base64(self):
        self.service.pairing.revoke(self.service.identity)
        await self.service._handle_pairing_message(json.dumps({"op": "begin"}).encode())
        begin = json.loads(self.service.gatt.pairing_sent[-1])
        self.assertEqual(begin["op"], "begin")
        for field in ("android_public", "android_nonce"):
            self.assertNotIn("=", begin[field])
            self.assertNotIn("+", begin[field])
            self.assertNotIn("/", begin[field])
        iphone_private, iphone_public = generate_keypair()
        iphone_nonce = b"\x55" * 32
        await self.service._handle_pairing_message(
            json.dumps(
                {
                    "op": "prepare",
                    "challenge_id": begin["challenge_id"],
                    "iphone_public": b64url_encode(iphone_public),
                    "iphone_nonce": b64url_encode(iphone_nonce),
                }
            ).encode()
        )
        prepared = json.loads(self.service.gatt.pairing_sent[-1])
        android_public = b64url_decode(begin["android_public"])
        android_nonce = b64url_decode(begin["android_nonce"])
        transcript = encode_transcript(
            "mu300-test-agent", android_public, iphone_public, android_nonce, iphone_nonce
        )
        material = derive_pairing(iphone_private, android_public, transcript)
        self.assertEqual(prepared["sas"], material.sas)
        await self.service._handle_pairing_message(
            json.dumps(
                {
                    "op": "confirm",
                    "challenge_id": begin["challenge_id"],
                    "iphone_public": b64url_encode(iphone_public),
                    "iphone_nonce": b64url_encode(iphone_nonce),
                    "sas": material.sas,
                }
            ).encode()
        )
        ready = json.loads(self.service.gatt.pairing_sent[-1])
        self.assertTrue(ready["ready"])
        self.assertNotIn("=", ready["confirmation_tag"])
        self.assertNotIn("+", ready["confirmation_tag"])
        self.assertNotIn("/", ready["confirmation_tag"])
        self.assertEqual(self.service.pairing.pairing_key(), material.pairing_key)

    async def test_device_info_authentication_and_outgoing_flow(self):
        await self.service._handle_control_message(
            self.envelope("device_info")
        )
        self.assertIsNotNone(self.service.control_session_id)
        response = self.responses()[-1]
        self.assertEqual(response.command, "response")
        body = json.loads(response.ciphertext)
        self.assertTrue(body["ok"])
        metadata = json.loads(body["detail"])
        self.assertEqual(metadata["agent_id"], "mu300-test-agent")
        self.assertEqual(metadata["sim_slots"][0]["id"], "0")

        self.service.airsim.active = None
        await self.service._handle_control_message(
            self.envelope(
                "dial",
                call_id="phone-call",
                generation=2,
                fields={"number": "10086"},
            )
        )
        self.assertIn(("dial", "10086"), self.service.airsim.calls)
        self.assertIsNotNone(self.service.call)
        self.assertEqual(self.service.call.phone_call_id, "phone-call")

        self.service.airsim.active = {
            "id": "mu300-local-1",
            "direction": "outgoing",
            "state": "dialing",
            "number": "10086",
        }
        await self.service._apply_call_snapshot(self.service.airsim.calls_status())
        self.assertEqual(self.service.call.local_call_id, "mu300-local-1")
        self.assertEqual(len(self.events()), 0)

        self.service.airsim.active = {
            "id": "mu300-local-1",
            "direction": "outgoing",
            "state": "active",
            "number": "10086",
        }
        await self.service._apply_call_snapshot(self.service.airsim.calls_status())
        self.assertEqual(len(self.events()), 1)
        event = self.events()[-1]
        self.assertEqual(event.call_id, "phone-call")
        self.assertEqual(event.generation, 2)
        self.assertEqual(json.loads(event.ciphertext)["state"], "active")

        await self.service._handle_control_message(
            self.envelope("end", call_id="phone-call", generation=2)
        )
        self.assertIn(("hangup", "mu300-local-1"), self.service.airsim.calls)
        self.assertTrue(self.service.call.ending)

        self.service.airsim.active = None
        self.service.airsim.history = [
            {
                "id": "mu300-local-1",
                "direction": "outgoing",
                "state": "ended",
                "number": "10086",
            }
        ]
        await self.service._apply_call_snapshot(self.service.airsim.calls_status())
        self.assertIsNone(self.service.call)
        self.assertEqual(self.events()[-1].call_id, "phone-call")
        self.assertEqual(json.loads(self.events()[-1].ciphertext)["state"], "ended")

    async def test_active_call_is_adopted_and_reannounced_on_new_session(self):
        local = {
            "id": "mu300-local-already-active",
            "direction": "incoming",
            "state": "active",
            "number": "10010",
        }
        self.service.airsim.active = local
        await self.service._apply_call_snapshot(self.service.airsim.calls_status())
        self.assertIsNone(self.service.call)

        await self.service._handle_control_message(self.envelope("device_info"))
        await self.service._apply_call_snapshot(self.service.airsim.calls_status())
        self.assertIsNotNone(self.service.call)
        ctx = self.service.call
        self.assertEqual(ctx.phone_call_id, local["id"])
        self.assertEqual(ctx.local_call_id, local["id"])
        self.assertEqual(self.events()[-1].call_id, local["id"])
        self.assertEqual(json.loads(self.events()[-1].ciphertext)["state"], "active")
        generation = ctx.generation

        new_session = b"\x09" * 16
        await self.service._handle_control_message(
            self.envelope("device_info", session_id=new_session)
        )
        self.assertEqual(self.service.control_session_id, new_session)
        self.assertIsNone(self.service.call.sent_state)
        before = len(self.events())
        await self.service._apply_call_snapshot(self.service.airsim.calls_status())
        self.assertEqual(len(self.events()), before + 1)
        event = self.events()[-1]
        self.assertEqual(event.call_id, local["id"])
        self.assertEqual(event.generation, generation)
        self.assertEqual(json.loads(event.ciphertext)["state"], "active")

    async def test_device_info_survives_local_agent_outage(self):
        first = self.service._device_info()
        self.assertEqual(first["agent_id"], self.service.identity)
        self.assertTrue(first["sim_slots"])

        def unavailable():
            raise AirsimError("local AirSIM agent unavailable")

        self.service.airsim.health = unavailable
        cached = self.service._device_info()
        self.assertEqual(cached["agent_id"], self.service.identity)
        self.assertEqual(cached["device_name"], "AirSIM MU300")
        self.assertEqual(cached["sim_slots"], first["sim_slots"])

    async def test_incoming_answer_and_end(self):
        await self.service._handle_control_message(self.envelope("device_info"))
        self.service.airsim.active = {
            "id": "mu300-local-in",
            "direction": "incoming",
            "state": "incoming",
            "number": "10010",
        }
        await self.service._apply_call_snapshot(self.service.airsim.calls_status())
        self.assertIsNotNone(self.service.call)
        self.assertEqual(self.service.call.phone_call_id, "mu300-local-in")
        self.assertEqual(self.events()[-1].call_id, "mu300-local-in")
        generation = self.service.call.generation

        await self.service._handle_control_message(
            self.envelope("answer", call_id="mu300-local-in", generation=generation)
        )
        self.assertIn(("answer", "mu300-local-in"), self.service.airsim.calls)
        self.service.airsim.active = {
            "id": "mu300-local-in",
            "direction": "incoming",
            "state": "active",
            "number": "10010",
        }
        await self.service._apply_call_snapshot(self.service.airsim.calls_status())
        self.assertEqual(json.loads(self.events()[-1].ciphertext)["state"], "active")

        await self.service._handle_control_message(
            self.envelope("end", call_id="mu300-local-in", generation=generation)
        )
        self.assertIn(("hangup", "mu300-local-in"), self.service.airsim.calls)
        self.service.airsim.active = None
        self.service.airsim.history = [
            {
                "id": "mu300-local-in",
                "direction": "incoming",
                "state": "ended",
                "number": "10010",
            }
        ]
        await self.service._apply_call_snapshot(self.service.airsim.calls_status())
        self.assertIsNone(self.service.call)
        self.assertEqual(json.loads(self.events()[-1].ciphertext)["state"], "ended")

    async def test_media_start_and_encrypted_uplink(self):
        from protocol import AudioPacket, encode_audio_fragments
        from media import seal_audio

        # FakeAirsim.open_pcm is patched onto the instance below.
        self.service.airsim.open_pcm = lambda timeout=6.0: self.service.airsim.open_pcm_impl()
        bridge = FakePCMBridge()
        self.service.airsim.open_pcm_impl = lambda: bridge
        self.service.gatt.audio_fragments = []

        def notify_audio(fragments):
            self.service.gatt.audio_fragments.extend(fragments)

        self.service.gatt.notify_audio = notify_audio
        await self.service._handle_control_message(self.envelope("device_info"))
        await self.service._handle_control_message(
            self.envelope(
                "dial", call_id="phone-media", generation=1, fields={"number": "10086"}
            )
        )
        self.service.airsim.active = {
            "id": "mu300-local-media",
            "direction": "outgoing",
            "state": "active",
            "number": "10086",
        }
        await self.service._apply_call_snapshot(self.service.airsim.calls_status())
        self.assertEqual(self.events()[-1].generation, 1)

        await self.service._handle_control_message(
            self.envelope(
                "start_media", call_id="phone-media", generation=1
            )
        )
        response = self.responses()[-1]
        body = json.loads(response.ciphertext)
        self.assertTrue(body["ok"])
        self.assertEqual(body["detail"], "media_ready")
        self.assertIsNotNone(self.service.media)
        await asyncio.sleep(0.15)
        self.assertTrue(self.service.media.running)
        self.assertTrue(self.service.gatt.audio_fragments)

        media_key = derive_session_keys(
            self.material.pairing_key, self.session_id, "phone-media", 1
        ).media
        pcm = b"".join(((index * 100 - 5000) & 0xFFFF).to_bytes(2, "little") for index in range(160))
        from protocol import encode_mulaw, decode_mulaw
        compressed = encode_mulaw(pcm)
        payload, tag = seal_audio(
            compressed, media_key, uplink=True, stream_id=1, sequence=0, timestamp=0
        )
        packet = AudioPacket(0, 1, 1, 0, 0, payload, tag)
        for fragment in encode_audio_fragments(packet, 182):
            self.service._on_audio_write(fragment, {})
        await asyncio.sleep(0.2)
        self.assertTrue(bridge.written)
        self.assertEqual(bridge.written[0], decode_mulaw(compressed))

        await self.service._stop_media()
        self.assertTrue(bridge.closed)

    async def test_end_before_local_active_is_deferred(self):
        await self.service._handle_control_message(self.envelope("device_info"))
        await self.service._handle_control_message(
            self.envelope(
                "dial", call_id="phone-early", generation=1, fields={"number": "10086"}
            )
        )
        await self.service._handle_control_message(
            self.envelope("end", call_id="phone-early", generation=1)
        )
        self.assertTrue(self.service.call.ending)
        self.service.airsim.active = {
            "id": "mu300-local-early",
            "direction": "outgoing",
            "state": "active",
            "number": "10086",
        }
        await self.service._apply_call_snapshot(self.service.airsim.calls_status())
        self.assertIn(("hangup", "mu300-local-early"), self.service.airsim.calls)
        self.assertEqual(len(self.events()), 0)


if __name__ == "__main__":
    unittest.main()
