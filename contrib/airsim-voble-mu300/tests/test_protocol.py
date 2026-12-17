import unittest

from wire import b64url_decode, b64url_encode

from pairing import (
    ReplayWindow,
    authentication_message,
    authentication_tag,
    confirmation_tag,
    derive_pairing,
    derive_session_keys,
    encode_transcript,
    public_key,
    reconnect_tag,
    verify_tag,
)
from protocol import (
    AudioPacket,
    AudioReassembler,
    ControlEnvelope,
    MessageReassembler,
    ProtocolError,
    decode_control,
    decode_mulaw,
    encode_audio_fragments,
    encode_control,
    encode_message_fragments,
    encode_mulaw,
    linear_to_mulaw,
    mulaw_to_linear,
)


class WireEncodingTests(unittest.TestCase):
    def test_ios_urlsafe_unpadded_fields(self):
        raw = bytes(range(32))
        encoded = b64url_encode(raw)
        self.assertEqual(len(encoded), 43)
        self.assertNotIn("=", encoded)
        self.assertNotIn("+", encoded)
        self.assertNotIn("/", encoded)
        self.assertEqual(b64url_decode(encoded), raw)
        self.assertEqual(b64url_decode(encoded + "="), raw)
        # Standard padded Base64 is accepted by the tolerant decoder too.
        import base64

        standard = base64.b64encode(raw).decode()
        self.assertEqual(b64url_decode(standard), raw)

    def test_decode_rejects_invalid_characters(self):
        with self.assertRaises(Exception):
            b64url_decode("not*base64")


class PairingVectorTests(unittest.TestCase):
    def setUp(self):
        self.android_private = bytes(range(1, 33))
        self.iphone_private = bytes(range(33, 65))
        self.android_public = public_key(self.android_private)
        self.iphone_public = public_key(self.iphone_private)
        self.transcript = encode_transcript(
            "samsung-test",
            self.android_public,
            self.iphone_public,
            b"\x11" * 32,
            b"\x22" * 32,
        )

    def test_matches_ios_reference_vector(self):
        material = derive_pairing(self.android_private, self.iphone_public, self.transcript)
        self.assertEqual(
            material.pairing_key.hex(),
            "41cef6294f3575441997664149bd8a014c8db026ad3a5312410be90f7d76c48a",
        )
        self.assertEqual(material.sas, "922247")
        self.assertEqual(
            reconnect_tag(material.pairing_key, self.transcript).hex(),
            "a09d46e2afc3444bffc9013831d265c7",
        )
        remote = derive_pairing(self.iphone_private, self.android_public, self.transcript)
        self.assertEqual(remote, material)
        self.assertEqual(len(confirmation_tag(material.pairing_key, "challenge-1")), 16)

    def test_session_keys_are_distinct_and_context_bound(self):
        material = derive_pairing(self.android_private, self.iphone_public, self.transcript)
        first = derive_session_keys(material.pairing_key, b"\x03" * 16, "call-1", 1)
        again = derive_session_keys(material.pairing_key, b"\x03" * 16, "call-1", 1)
        other = derive_session_keys(material.pairing_key, b"\x04" * 16, "call-1", 1)
        self.assertEqual(first, again)
        self.assertNotEqual(first, other)
        self.assertEqual(len({first.control, first.media, first.reconnect}), 3)
        self.assertEqual(len(first.control), 32)

    def test_authentication_and_replay(self):
        key = bytes(range(32))
        message = authentication_message(b"nonce", 1_700_000_000_000, b"prefix")
        tag = authentication_tag(message, key)
        self.assertTrue(verify_tag(message, tag, key))
        self.assertFalse(verify_tag(message + b"x", tag, key))
        now = 1_700_000_000_000
        window = ReplayWindow(maximum_age_ms=30_000, capacity=2)
        self.assertTrue(window.accept(b"a", now, now))
        self.assertFalse(window.accept(b"a", now, now))
        self.assertTrue(window.accept(b"b", now, now))
        self.assertTrue(window.accept(b"c", now, now))
        self.assertTrue(window.accept(b"a", now, now))  # evicted from bounded cache
        self.assertFalse(window.accept(b"d", now - 40_000, now))
        window.revoke()
        self.assertFalse(window.accept(b"e", now, now))


class ProtocolTests(unittest.TestCase):
    def test_control_envelope_roundtrip_and_header(self):
        envelope = ControlEnvelope(
            command="answer",
            call_id="call-7",
            generation=0x0102030405060708,
            session_id=b"\x01\x02\x03\x04",
            nonce=b"\x00" * 12,
            ciphertext=b"\x06\x07\x08",
            authentication_tag=b"\x00" * 16,
        )
        encoded = encode_control(envelope)
        self.assertEqual(encoded[4:12], bytes(range(1, 9)))
        self.assertEqual(decode_control(encoded), envelope)

    def test_message_fragmentation_roundtrip(self):
        payload = bytes(range(256)) * 3
        for packet_length in (20, 23, 185, 247):
            fragments = encode_message_fragments(payload, 2, 0x1234, packet_length)
            self.assertTrue(all(len(value) <= packet_length for value in fragments))
            reassembler = MessageReassembler()
            decoded = None
            for fragment in fragments:
                decoded = reassembler.append(fragment, now=10.0) or decoded
            self.assertIsNotNone(decoded)
            self.assertEqual(decoded.message_id, 0x1234)
            self.assertEqual(decoded.payload, payload)

    def test_audio_vector_and_roundtrip(self):
        packet = AudioPacket(
            flags=0,
            codec=1,
            stream_id=7,
            sequence=0x01020304,
            sample_timestamp=0x05060708,
            payload=b"\x00\x7f\x80\xff",
            authentication_tag=b"\xa5" * 16,
        )
        expected = bytes(
            b"\xa5\x5a\x01\x01\x00\x01\x07"
            + bytes.fromhex("0102030405060708")
            + b"\x00\x01\x14\x00\x7f\x80\xff"
            + b"\xa5" * 16
        )
        self.assertEqual(encode_audio_fragments(packet, 247)[0], expected)
        for packet_length in (23, 185, 247):
            fragments = encode_audio_fragments(packet, packet_length)
            self.assertTrue(all(len(value) <= packet_length for value in fragments))
            reassembler = AudioReassembler()
            decoded = None
            for fragment in fragments:
                decoded = reassembler.append(fragment, now=10.0) or decoded
            self.assertEqual(decoded, packet)

    def test_mulaw_matches_reference_algorithm(self):
        self.assertEqual(linear_to_mulaw(0), 0xFF)
        self.assertEqual(mulaw_to_linear(0xFF), 0)
        self.assertEqual(mulaw_to_linear(0x7F), 0)
        self.assertEqual(mulaw_to_linear(0x00), -32124)
        self.assertEqual(mulaw_to_linear(0x80), 32124)
        self.assertEqual(linear_to_mulaw(32124), 0x80)
        self.assertEqual(linear_to_mulaw(-32124), 0x00)
        samples = [0, 1, -1, 1000, -1000, 12345, -12345, 32767, -32768]
        for sample in samples:
            encoded = linear_to_mulaw(sample)
            decoded = mulaw_to_linear(encoded)
            # G.711 is lossy; re-encoding the decoded sample need not reproduce
            # the same code for values near a segment boundary.
            self.assertLessEqual(abs(decoded - sample), 1024)
        pcm = b"".join(value.to_bytes(2, "little", signed=True) for value in samples)
        self.assertEqual(len(encode_mulaw(pcm)), len(samples))
        self.assertEqual(len(decode_mulaw(encode_mulaw(pcm))), len(pcm))

    def test_invalid_message_type_rejected(self):
        with self.assertRaises(ProtocolError):
            encode_message_fragments(b"x", 9, 1, 23)


if __name__ == "__main__":
    unittest.main()
