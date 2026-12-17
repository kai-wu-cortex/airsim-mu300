import socket
import threading
import unittest

from airsim_api import AirsimLocal, PCMBridge


class PCMBridgeTests(unittest.TestCase):
    def test_pcm_handshake_and_bidirectional_frames(self):
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(3)
        port = listener.getsockname()[1]
        received = []
        downlink = bytes((index % 256) for index in range(320))
        uplink = bytes(((index + 17) % 256) for index in range(320))
        failure = []

        def serve():
            try:
                conn, _ = listener.accept()
                conn.settimeout(3)
                hello = b""
                while len(hello) < 11:
                    hello += conn.recv(11 - len(hello))
                if hello != PCMBridge.HELLO:
                    failure.append("bad hello")
                conn.sendall(PCMBridge.READY + downlink)
                data = b""
                while len(data) < 320:
                    data += conn.recv(320 - len(data))
                received.append(data)
                conn.close()
            except Exception as error:
                failure.append(str(error))
            finally:
                listener.close()

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        bridge = PCMBridge("127.0.0.1", port, timeout=2)
        bridge.open()
        self.assertTrue(bridge.ready)
        self.assertEqual(bridge.read_frame(), downlink)
        bridge.write(uplink)
        bridge.close()
        thread.join(timeout=3)
        self.assertEqual(failure, [])
        self.assertEqual(received, [uplink])

    def test_airsim_local_opens_pcm(self):
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(3)
        port = listener.getsockname()[1]
        ready = threading.Event()

        def serve():
            conn, _ = listener.accept()
            conn.recv(11)
            conn.sendall(PCMBridge.READY)
            ready.set()
            conn.close()

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        client = AirsimLocal(pcm_host="127.0.0.1", pcm_port=port)
        bridge = client.open_pcm(timeout=2)
        self.assertTrue(ready.wait(2))
        self.assertTrue(bridge.ready)
        bridge.close()
        thread.join(timeout=2)
        listener.close()


if __name__ == "__main__":
    unittest.main()
