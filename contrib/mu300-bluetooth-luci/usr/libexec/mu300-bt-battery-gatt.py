#!/usr/bin/python3
"""Expose the router's own battery level as the standard BLE Battery Service."""
import asyncio
from pathlib import Path

from dbus_fast import BusType, Variant
from dbus_fast.aio import MessageBus
from dbus_fast.constants import PropertyAccess
from dbus_fast.service import ServiceInterface, method, dbus_property

BLUEZ = "org.bluez"
ADAPTER = "/org/bluez/hci0"
APP = "/org/mu300/ble"
SERVICE = APP + "/service0"
CHAR = SERVICE + "/char0"
STATUS_CHAR = SERVICE + "/status0"
ADVERTISEMENT = "/org/mu300/battery_advertisement"
SERVICE_IFACE = "org.bluez.GattService1"
CHAR_IFACE = "org.bluez.GattCharacteristic1"
CAPACITY = Path("/sys/class/power_supply/sc27xx-fgu/capacity")
BATTERY_STATUS = Path("/sys/class/power_supply/sc27xx-fgu/status")
CHARGER_ONLINE = Path("/sys/class/power_supply/bq256xx-charger/online")


def read_level():
    try:
        value = int(CAPACITY.read_text().strip())
        return max(0, min(100, value))
    except (OSError, ValueError):
        return 0


def bls_power_state():
    try:
        status = BATTERY_STATUS.read_text().strip().lower()
    except OSError:
        status = ""
    try:
        online = CHARGER_ONLINE.read_text().strip() == "1"
    except OSError:
        online = False
    level = read_level()
    if status == "charging":
        charge_state = 1
    elif status == "discharging":
        charge_state = 2
    elif status in ("full", "not charging"):
        charge_state = 3 if online else 2
    else:
        charge_state = 0
    if level <= 5:
        charge_level = 3
    elif level <= 15:
        charge_level = 2
    else:
        charge_level = 1
    # Battery present, wired power source, charge state and charge level.
    power_state = 1 | ((1 if online else 0) << 1)
    power_state |= charge_state << 5
    power_state |= charge_level << 7
    return power_state & 0xffff


def bls_value():
    # Flags bit 1: the optional Battery Level field is present; no identifier
    # and no additional status. The battery level is byte-compatible with the
    # standard Battery Level characteristic.
    power_state = bls_power_state()
    return bytes([0x02, power_state & 0xff, power_state >> 8, read_level()])


class BatteryAdvertisement(ServiceInterface):
    def __init__(self):
        super().__init__("org.bluez.LEAdvertisement1")

    @dbus_property(access=PropertyAccess.READ)
    def Type(self) -> "s":
        return "peripheral"

    @dbus_property(access=PropertyAccess.READ)
    def ServiceUUIDs(self) -> "as":
        return ["0000180f-0000-1000-8000-00805f9b34fb"]

    @dbus_property(access=PropertyAccess.READ)
    def LocalName(self) -> "s":
        return "MU300"

    @method()
    def Release(self):
        pass


class Application(ServiceInterface):
    def __init__(self):
        super().__init__("org.freedesktop.DBus.ObjectManager")

    @method()
    def GetManagedObjects(self) -> "a{oa{sa{sv}}}":
        return {
            SERVICE: {
                SERVICE_IFACE: {
                    "UUID": Variant("s", "0000180f-0000-1000-8000-00805f9b34fb"),
                    "Primary": Variant("b", True),
                    "Includes": Variant("ao", []),
                }
            },
            CHAR: {
                CHAR_IFACE: {
                    "UUID": Variant("s", "00002a19-0000-1000-8000-00805f9b34fb"),
                    "Service": Variant("o", SERVICE),
                    "Flags": Variant("as", ["read", "notify"]),
                    "Value": Variant("ay", bytes([read_level()])),
                }
            },
            STATUS_CHAR: {
                CHAR_IFACE: {
                    "UUID": Variant("s", "00002bed-0000-1000-8000-00805f9b34fb"),
                    "Service": Variant("o", SERVICE),
                    "Flags": Variant("as", ["read", "notify"]),
                    "Value": Variant("ay", bls_value()),
                }
            },
        }


class BatteryService(ServiceInterface):
    def __init__(self):
        super().__init__(SERVICE_IFACE)

    @dbus_property(access=PropertyAccess.READ)
    def UUID(self) -> "s":
        return "0000180f-0000-1000-8000-00805f9b34fb"

    @dbus_property(access=PropertyAccess.READ)
    def Primary(self) -> "b":
        return True

    @dbus_property(access=PropertyAccess.READ)
    def Includes(self) -> "ao":
        return []


class BatteryLevelStatus(ServiceInterface):
    def __init__(self):
        super().__init__(CHAR_IFACE)
        self.value = bls_value()
        self.notifying = False

    @dbus_property(access=PropertyAccess.READ)
    def UUID(self) -> "s":
        return "00002bed-0000-1000-8000-00805f9b34fb"

    @dbus_property(access=PropertyAccess.READ)
    def Service(self) -> "o":
        return SERVICE

    @dbus_property(access=PropertyAccess.READ)
    def Flags(self) -> "as":
        return ["read", "notify"]

    @dbus_property(access=PropertyAccess.READ)
    def Value(self) -> "ay":
        return self.value

    @method()
    def ReadValue(self, options: "a{sv}") -> "ay":
        self.value = bls_value()
        return self.value

    @method()
    def StartNotify(self):
        self.notifying = True

    @method()
    def StopNotify(self):
        self.notifying = False

    async def poll(self):
        while True:
            await asyncio.sleep(30)
            new_value = bls_value()
            power_changed = new_value[1:3] != self.value[1:3]
            self.value = new_value
            if power_changed and self.notifying:
                # Apple reads power-state changes from Battery Level Status;
                # battery-level changes stay on the Battery Level characteristic.
                self.emit_properties_changed({"Value": new_value})


class BatteryLevel(ServiceInterface):
    def __init__(self):
        super().__init__(CHAR_IFACE)
        self.value = bytes([read_level()])
        self.notifying = False

    @dbus_property(access=PropertyAccess.READ)
    def UUID(self) -> "s":
        return "00002a19-0000-1000-8000-00805f9b34fb"

    @dbus_property(access=PropertyAccess.READ)
    def Service(self) -> "o":
        return SERVICE

    @dbus_property(access=PropertyAccess.READ)
    def Flags(self) -> "as":
        return ["read", "notify"]

    @dbus_property(access=PropertyAccess.READ)
    def Value(self) -> "ay":
        return self.value

    @method()
    def ReadValue(self, options: "a{sv}") -> "ay":
        self.value = bytes([read_level()])
        return self.value

    @method()
    def StartNotify(self):
        self.notifying = True

    @method()
    def StopNotify(self):
        self.notifying = False

    async def poll(self):
        while True:
            await asyncio.sleep(30)
            new_value = bytes([read_level()])
            if new_value != self.value:
                self.value = new_value
                if self.notifying:
                    self.emit_properties_changed({"Value": self.value})


async def main():
    bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
    application = Application()
    battery_service = BatteryService()
    battery_level = BatteryLevel()
    battery_status = BatteryLevelStatus()
    bus.export(APP, application)
    bus.export(SERVICE, battery_service)
    bus.export(CHAR, battery_level)
    bus.export(STATUS_CHAR, battery_status)

    introspection = await bus.introspect(BLUEZ, ADAPTER)
    adapter = bus.get_proxy_object(BLUEZ, ADAPTER, introspection)
    manager = adapter.get_interface("org.bluez.GattManager1")
    await manager.call_register_application(APP, {})
    bus.export(ADVERTISEMENT, BatteryAdvertisement())
    advertising = adapter.get_interface("org.bluez.LEAdvertisingManager1")
    await advertising.call_register_advertisement(ADVERTISEMENT, {})
    print("Registered BLE Battery Service (0x180F), Battery Level Status (0x2BED) and advertisement", flush=True)
    await asyncio.gather(battery_level.poll(), battery_status.poll())


if __name__ == "__main__":
    asyncio.run(main())
