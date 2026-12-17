import json
import tempfile
import unittest
from pathlib import Path

from wire import b64url_decode, b64url_encode

from pairing import (
    authentication_message,
    authentication_tag,
    confirmation_tag,
    derive_session_keys,
    encode_transcript,
    generate_keypair,
    public_key,
    verify_tag,
)
from pairing_manager import PairingManager, envelope_prefix
from protocol import ControlEnvelope, encode_control


def b64(value: bytes) -> str:
    return b64url_encode(value)


class PairingManagerTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.store = Path(self.tempdir.name) / "pairings.json"
        self.identity = "mu300-test-identity"
        self.manager = PairingManager(self.store, self.identity, clock=lambda: 1_000_000)

    def tearDown(self):
        self.tempdir.cleanup()

    def _initial_pairing(self, manager=None):
        manager = manager or self.manager
        begin = manager.begin()
        self.assertEqual(begin["android_identity"], self.identity)
        iphone_private, iphone_public = generate_keypair()
        iphone_nonce = b"\x22" * 32
        transcript = encode_transcript(
            self.identity,
            b64url_decode(begin["android_public"]),
            iphone_public,
            b64url_decode(begin["android_nonce"]),
            iphone_nonce,
        )
        material = manager.preview(
            begin["challenge_id"],
            iphone_public,
            iphone_nonce,
        )
        ready = manager.confirm(
            begin["challenge_id"],
            iphone_public,
            iphone_nonce,
            material.sas,
        )
        return begin, iphone_private, iphone_public, iphone_nonce, transcript, material, ready

    def test_initial_pairing_and_reconnect(self):
        begin = self.manager.begin()
        iphone_private, iphone_public = generate_keypair()
        iphone_nonce = b"\x22" * 32
        material = self.manager.preview(begin["challenge_id"], iphone_public, iphone_nonce)
        self.assertEqual(len(material.pairing_key), 32)
        self.assertRegex(material.sas, r"^\d{6}$")
        ready = self.manager.confirm(
            begin["challenge_id"], iphone_public, iphone_nonce, material.sas
        )
        self.assertEqual(ready.pairing_key, material.pairing_key)
        self.assertEqual(self.manager.pairing_key(), material.pairing_key)
        self.assertTrue(
            verify_tag(
                b"AirSIM/VoBLE/v1/ready" + begin["challenge_id"].encode(),
                b64url_decode(self.manager.ready_payload(begin["challenge_id"], ready)["confirmation_tag"]),
                material.pairing_key,
            )
        )

        # A reconnect uses the previously stored key to authenticate the new
        # ephemeral transcript, then rotates to the newly derived pairing key.
        reconnect_begin = self.manager.begin()
        reconnect_private, reconnect_public = generate_keypair()
        reconnect_nonce = b"\x33" * 32
        transcript = encode_transcript(
            self.identity,
            b64url_decode(reconnect_begin["android_public"]),
            reconnect_public,
            b64url_decode(reconnect_begin["android_nonce"]),
            reconnect_nonce,
        )
        tag = authentication_tag(
            b"AirSIM/VoBLE/v1/reconnect" + transcript,
            material.pairing_key,
        )
        new_material = self.manager.confirm_reconnect(
            reconnect_begin["challenge_id"],
            reconnect_public,
            reconnect_nonce,
            tag,
        )
        self.assertNotEqual(new_material.pairing_key, material.pairing_key)
        self.assertEqual(self.manager.pairing_key(), new_material.pairing_key)

    def test_reconnect_accepts_previous_key_until_peer_confirms_ready(self):
        begin = self.manager.begin()
        _, iphone_public = generate_keypair()
        nonce = b"\x22" * 32
        initial = self.manager.preview(begin["challenge_id"], iphone_public, nonce)
        self.manager.confirm(begin["challenge_id"], iphone_public, nonce, initial.sas)
        self.assertEqual(self.manager.pairing_key(), initial.pairing_key)

        def reconnect(previous_key):
            reconnect_begin = self.manager.begin()
            _, public = generate_keypair()
            reconnect_nonce = b"\x33" * 32
            transcript = encode_transcript(
                self.identity,
                b64url_decode(reconnect_begin["android_public"]),
                public,
                b64url_decode(reconnect_begin["android_nonce"]),
                reconnect_nonce,
            )
            tag = authentication_tag(
                b"AirSIM/VoBLE/v1/reconnect" + transcript, previous_key
            )
            return self.manager.confirm_reconnect(
                reconnect_begin["challenge_id"], public, reconnect_nonce, tag
            )

        first_reconnect = reconnect(initial.pairing_key)
        self.assertNotEqual(first_reconnect.pairing_key, initial.pairing_key)
        # The iPhone may miss the ready indication and retry with the key it
        # still has.  Accept that key for a bounded grace period so the pairing
        # can converge instead of becoming permanently unusable.
        second_reconnect = reconnect(initial.pairing_key)
        self.assertNotEqual(second_reconnect.pairing_key, first_reconnect.pairing_key)
        self.assertEqual(self.manager.pairing_key(), second_reconnect.pairing_key)

    def test_control_authentication_and_replay(self):
        _, _, iphone_public, iphone_nonce, _, material, _ = self._initial_pairing()
        session_id = b"\x03" * 16
        nonce = b"\x04" * 12
        timestamp = 1_000_000
        body = {
            "timestamp_ms": timestamp,
            "request_id": "request-1",
            "number": "",
        }
        plaintext = json.dumps(body, separators=(",", ":")).encode()
        unsigned = ControlEnvelope(
            "device_info", "", 0, session_id, nonce, plaintext, b"\x00" * 16
        )
        prefix = encode_control(unsigned)[:-16]
        keys = derive_session_keys(material.pairing_key, session_id, "", 0)
        tag = authentication_tag(
            authentication_message(nonce, timestamp, prefix), keys.control
        )
        envelope = ControlEnvelope(
            "device_info", "", 0, session_id, nonce, plaintext, tag
        )
        accepted, accepted_keys = self.manager.authenticate_control(envelope)
        self.assertEqual(accepted, body)
        self.assertEqual(accepted_keys.control, keys.control)
        with self.assertRaises(Exception):
            self.manager.authenticate_control(envelope)

    def test_initial_pairing_cannot_overwrite_existing_credential(self):
        nonce1 = bytes([0x22]) * 32
        nonce2 = bytes([0x33]) * 32
        begin = self.manager.begin()
        _, iphone_public = generate_keypair()
        material = self.manager.preview(begin["challenge_id"], iphone_public, nonce1)
        self.manager.confirm(begin["challenge_id"], iphone_public, nonce1, material.sas)
        second = self.manager.begin()
        _, second_public = generate_keypair()
        second_material = self.manager.preview(second["challenge_id"], second_public, nonce2)
        with self.assertRaises(Exception):
            self.manager.confirm(second["challenge_id"], second_public, nonce2, second_material.sas)
        self.assertEqual(self.manager.pairing_key(), material.pairing_key)

    def test_wrong_sas_is_rejected(self):
        begin = self.manager.begin()
        _, iphone_public = generate_keypair()
        with self.assertRaises(Exception):
            self.manager.confirm(begin["challenge_id"], iphone_public, b"\x22" * 32, "000000")
        self.assertFalse(self.manager.has_pairing())


if __name__ == "__main__":
    unittest.main()
