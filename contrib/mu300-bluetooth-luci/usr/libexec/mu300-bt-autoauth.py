#!/usr/bin/python3
"""Auto-authorize PAN/service requests for phones paired with the U30.

The stock bluetoothctl NoInputNoOutput agent does not answer Service1
authorization requests, which makes Android PAN connections time out. This
agent answers those requests and also accepts the pairing confirmation inside
the existing time-limited pairing window.
"""

import asyncio

from dbus_fast import BusType
from dbus_fast.aio import MessageBus
from dbus_fast.service import ServiceInterface, method

AGENT_PATH = "/org/mu300/agent"
CAPABILITY = "NoInputNoOutput"


class Agent(ServiceInterface):
    def __init__(self):
        super().__init__("org.bluez.Agent1")

    @method()
    def Release(self):
        pass

    @method()
    def RequestPinCode(self, device: "o") -> "s":
        return "0000"

    @method()
    def DisplayPinCode(self, device: "o", pincode: "s"):
        pass

    @method()
    def RequestPasskey(self, device: "o") -> "u":
        return 0

    @method()
    def DisplayPasskey(self, device: "o", passkey: "u", entered: "q"):
        pass

    @method()
    def RequestConfirmation(self, device: "o", passkey: "u"):
        print("Auto-accepted pairing for %s" % device, flush=True)

    @method()
    def RequestAuthorization(self, device: "o", uuid: "s"):
        print("Auto-authorized %s for %s" % (device, uuid), flush=True)

    @method()
    def AuthorizeService(self, device: "o", uuid: "s"):
        print("Auto-authorized service %s for %s" % (uuid, device), flush=True)

    @method()
    def Cancel(self):
        pass


async def run_agent():
    bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
    bus.export(AGENT_PATH, Agent())
    intro = await bus.introspect("org.bluez", "/org/bluez")
    obj = bus.get_proxy_object("org.bluez", "/org/bluez", intro)
    manager = obj.get_interface("org.bluez.AgentManager1")
    await manager.call_register_agent(AGENT_PATH, CAPABILITY)
    await manager.call_request_default_agent(AGENT_PATH)
    print("Auto-authorizing BlueZ agent registered", flush=True)

    while True:
        await asyncio.sleep(30)
        try:
            await manager.call_register_agent(AGENT_PATH, CAPABILITY)
        except Exception:
            # Already registered is expected while bluetoothd is alive.
            pass
        try:
            await manager.call_request_default_agent(AGENT_PATH)
        except Exception as exc:
            print("Agent re-register failed: %s" % exc, flush=True)


async def main():
    while True:
        try:
            await run_agent()
        except Exception as exc:
            print("Agent service unavailable: %s" % exc, flush=True)
            await asyncio.sleep(3)


if __name__ == "__main__":
    asyncio.run(main())
