#!/usr/bin/python3
"""Minimal Hands-Free (HF) profile so phones treat U30 as a headset and keep the link."""
import asyncio
import os
import threading
import time
from pathlib import Path

from dbus_fast import BusType, Variant
from dbus_fast.aio import MessageBus
from dbus_fast.service import ServiceInterface, method

PROFILE = "/org/mu300/hfp"
UUID = "0000111e-0000-1000-8000-00805f9b34fb"
CAPACITY = Path("/sys/class/power_supply/sc27xx-fgu/capacity")
SESSION_DIR = Path("/run/mu300-bt-hfp")
# Apple accessory battery reporting over HFP: AT+XAPL announces battery support
# (feature bit 1), AT+IPHONEACCEV reports the level in ten steps (0-9).
XAPL = "AT+XAPL=01EC-0001-0100,2\r"
# Hands-Free record (profile id 0x111e, version 1.7). BlueZ adds the RFCOMM protocol descriptor.
RECORD = """<?xml version="1.0" encoding="UTF-8" ?>
<record>
  <attribute id="0x0001"><sequence><uuid value="0x111e"/></sequence></attribute>
  <attribute id="0x0004"><sequence><sequence><uuid value="0x0100"/><uint16 value="0x0107"/></sequence></sequence></attribute>
  <attribute id="0x0005"><sequence><uuid value="0x1002"/></sequence></attribute>
  <attribute id="0x0009"><sequence><sequence><uuid value="0x111e"/><uint16 value="0x0107"/></sequence></sequence></attribute>
  <attribute id="0x0100"><string value="MU300 Hands-Free"/></attribute>
  <attribute id="0x0311"><uint16 value="0x004f"/></attribute>
</record>"""


class Session:
    def __init__(self, device, fd):
        self.device = device
        self.fd = fd
        self.stop = False
        self.ok_count = 0
        self.xapl_sent = False
        self.xapl_ack = False
        self.last_battery = None
        self.token = os.urandom(8).hex()
        SESSION_DIR.mkdir(parents=True, exist_ok=True)
        self.marker = SESSION_DIR / device.rsplit("/", 1)[-1]
        self.marker.write_text(self.token)
        os.set_blocking(fd, False)
        threading.Thread(target=self.loop, daemon=True).start()

    def send(self, text):
        try:
            os.write(self.fd, text.encode("ascii"))
        except OSError as exc:
            print("HFP write failed:", exc, flush=True)

    def cleanup(self):
        try:
            if self.marker.read_text() == self.token:
                self.marker.unlink()
        except OSError:
            pass

    def init(self):
        # Basic HF startup: feature exchange, indicators, event reporting.
        self.send("AT+BRSF=159\r")
        self.send("AT+CIND=?\r")
        self.send("AT+CIND?\r")
        self.send("AT+CMER=3,0,0,1\r")
        self.send("AT+CHLD=?\r")
        # XAPL must be sent after the SLC; the response count is bounded and
        # falls back to a timer so a missing optional response cannot stop
        # battery reporting.
        threading.Thread(target=self.apple_battery, daemon=True).start()

    def battery_step(self):
        try:
            percent = int(CAPACITY.read_text().strip())
        except (OSError, ValueError):
            return None
        return max(0, min(9, percent // 10))

    def report_battery(self, force=False):
        step = self.battery_step()
        if step is None:
            return
        if not force and step == self.last_battery:
            return
        self.last_battery = step
        self.send("AT+IPHONEACCEV=1,1,%d\r" % step)
        print("HFP battery", step, flush=True)

    def apple_battery(self):
        deadline = time.monotonic() + 2
        while not self.stop and self.ok_count < 5 and time.monotonic() < deadline:
            time.sleep(0.05)
        if self.stop or self.xapl_sent:
            return
        self.xapl_sent = True
        self.send(XAPL)
        deadline = time.monotonic() + 1.5
        while not self.stop and not self.xapl_ack and time.monotonic() < deadline:
            time.sleep(0.05)
        self.report_battery(force=True)
        while not self.stop:
            time.sleep(30)
            self.report_battery()

    def loop(self):
        buf = b""
        started = False
        while not self.stop:
            try:
                data = os.read(self.fd, 512)
            except BlockingIOError:
                import time
                time.sleep(0.1)
                continue
            except OSError:
                break
            if not data:
                break
            buf += data
            while b"\r" in buf or b"\n" in buf:
                sep = min([x for x in (buf.find(b"\r"), buf.find(b"\n")) if x >= 0])
                line, buf = buf[:sep], buf[sep + 1:]
                if not line:
                    continue
                text = line.decode("ascii", "replace")
                print("HFP <-", text, flush=True)
                if text.strip() == "OK":
                    self.ok_count += 1
                if text.startswith("+XAPL:"):
                    self.xapl_ack = True
                if not started and text.startswith("+BRSF:"):
                    started = True
            # keep the socket read loop responsive
        try:
            os.close(self.fd)
        except OSError:
            pass
        self.cleanup()
        print("HFP session closed", self.device, flush=True)

    def close(self):
        self.stop = True
        self.cleanup()


class Profile(ServiceInterface):
    def __init__(self):
        super().__init__("org.bluez.Profile1")
        self.sessions = {}

    @method()
    def NewConnection(self, device: "o", fd: "h", options: "a{sv}"):
        print("HFP NewConnection", device, flush=True)
        s = Session(device, fd)
        self.sessions[device] = s
        s.init()

    @method()
    def RequestDisconnection(self, device: "o"):
        print("HFP RequestDisconnection", device, flush=True)
        s = self.sessions.pop(device, None)
        if s:
            s.close()

    @method()
    def Release(self):
        print("HFP Release", flush=True)


async def main():
    SESSION_DIR.mkdir(parents=True, exist_ok=True)
    for stale in SESSION_DIR.iterdir():
        if stale.is_file():
            stale.unlink()
    bus = await MessageBus(bus_type=BusType.SYSTEM, negotiate_unix_fd=True).connect()
    profile = Profile()
    bus.export(PROFILE, profile)
    intro = await bus.introspect("org.bluez", "/org/bluez")
    obj = bus.get_proxy_object("org.bluez", "/org/bluez", intro)
    manager = obj.get_interface("org.bluez.ProfileManager1")
    options = {
        "Name": Variant("s", "MU300 Hands-Free"),
        "Role": Variant("s", "client"),
        "RequireAuthentication": Variant("b", True),
        "RequireAuthorization": Variant("b", False),
        "AutoConnect": Variant("b", True),
        "Record": Variant("s", RECORD),
    }
    await manager.call_register_profile(PROFILE, UUID, options)
    print("HFP profile registered", flush=True)
    await bus.wait_for_disconnect()


if __name__ == "__main__":
    asyncio.run(main())
