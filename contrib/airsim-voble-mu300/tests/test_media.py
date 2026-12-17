import unittest

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from media import _aad, _nonce, open_audio, seal_audio
from protocol import (
    AudioPacket,
    AudioReassembler,
    decode_mulaw,
    encode_audio_fragments,
    encode_mulaw,
)


class MediaCipherTests(unittest.TestCase):
    def setUp(self):
        self.key = bytes(range(32))
        self.pcm = b"".join(
            ((index * 257 - 20000) & 0xFFFF).to_bytes(2, "little") for index in range(160)
        )
        self.encoded = encode_mulaw(self.pcm)

    def test_media_cipher_roundtrip_and_direction_binding(self):
        self.assertEqual(len(self.encoded), 160)
        self.assertEqual(len(decode_mulaw(self.encoded)), 320)
        payload, tag = seal_audio(
            self.encoded, self.key, uplink=True, stream_id=1, sequence=7, timestamp=160
        )
        self.assertEqual(len(payload), 160)
        self.assertEqual(len(tag), 16)
        self.assertEqual(
            open_audio(
                payload, tag, self.key, uplink=True, stream_id=1, sequence=7, timestamp=160
            ),
            self.encoded,
        )
        with self.assertRaises(Exception):
            open_audio(
                payload, tag, self.key, uplink=False, stream_id=1, sequence=7, timestamp=160
            )
        with self.assertRaises(Exception):
            open_audio(
                payload, tag, bytes(32), uplink=True, stream_id=1, sequence=7, timestamp=160
            )

    def test_nonce_and_aad_match_airsim_layout(self):
        # Direction 1 = uplink, 2 = downlink.  AAD includes sequence before
        # timestamp; nonce includes timestamp before sequence.
        self.assertEqual(
            _nonce(True, 1, 7, 160),
            bytes([1, 1, 0, 0]) + (160).to_bytes(4, "big") + (7).to_bytes(4, "big"),
        )
        self.assertEqual(
            _aad(False, 1, 7, 160),
            bytes([2, 1, 1]) + (7).to_bytes(4, "big") + (160).to_bytes(4, "big"),
        )

    def test_aes_gcm_layout_is_ciphertext_then_tag(self):
        payload, tag = seal_audio(
            self.encoded, self.key, uplink=False, stream_id=1, sequence=0, timestamp=0
        )
        combined = AESGCM(self.key).encrypt(
            _nonce(False, 1, 0, 0), self.encoded, _aad(False, 1, 0, 0)
        )
        self.assertEqual(payload, combined[:-16])
        self.assertEqual(tag, combined[-16:])

    def test_audio_packet_reassembly_with_encrypted_frame(self):
        payload, tag = seal_audio(
            self.encoded, self.key, uplink=False, stream_id=1, sequence=0, timestamp=0
        )
        packet = AudioPacket(0, 1, 1, 0, 0, payload, tag)
        for packet_length in (23, 185, 247):
            fragments = encode_audio_fragments(packet, packet_length)
            reassembler = AudioReassembler()
            decoded = None
            for fragment in fragments:
                decoded = reassembler.append(fragment, now=10.0) or decoded
            self.assertEqual(decoded, packet)


if __name__ == "__main__":
    unittest.main()
