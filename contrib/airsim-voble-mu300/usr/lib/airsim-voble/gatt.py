"""BlueZ GATT peripheral and advertisement for the AirSIM VoBLE service."""
import asyncio
import logging
from typing import Callable

from dbus_fast import BusType, Variant
from dbus_fast.aio import MessageBus
from dbus_fast.constants import PropertyAccess
from dbus_fast.service import ServiceInterface, dbus_property, method

from protocol import (
    MESSAGE_CONTROL,
    MESSAGE_PAIRING,
    encode_message_fragments,
)

LOGGER = logging.getLogger("airsim-voble")

BLUEZ = "org.bluez"
ADAPTER = "/org/bluez/hci0"
APP = "/org/airsim/voble"
SERVICE = APP + "/service0"
ADVERTISEMENT = APP + "/advertisement"

SERVICE_UUID = "7e57a000-7a17-4d9f-9a3c-41a17b1e0001"
CAPABILITY_UUID = "7e57a001-7a17-4d9f-9a3c-41a17b1e0001"
PAIRING_UUID = "7e57a002-7a17-4d9f-9a3c-41a17b1e0001"
CONTROL_RX_UUID = "7e57a003-7a17-4d9f-9a3c-41a17b1e0001"
CONTROL_TX_UUID = "7e57a004-7a17-4d9f-9a3c-41a17b1e0001"
AUDIO_UPLINK_UUID = "7e57a005-7a17-4d9f-9a3c-41a17b1e0001"
AUDIO_DOWNLINK_UUID = "7e57a006-7a17-4d9f-9a3c-41a17b1e0001"
DIAGNOSTICS_UUID = "7e57a007-7a17-4d9f-9a3c-41a17b1e0001"
SERVICE_IFACE = "org.bluez.GattService1"
CHARACTERISTIC_IFACE = "org.bluez.GattCharacteristic1"


def _option(options: dict, key: str, default=None):
    value = options.get(key, default)
    return getattr(value, "value", value)


def _as_bytes(value) -> bytes:
    return bytes(value)


class Characteristic(ServiceInterface):
    def __init__(
        self,
        uuid: str,
        flags: list[str],
        *,
        value: bytes = b"",
        read_callback: Callable[[dict], bytes] | None = None,
        write_callback: Callable[[bytes, dict], None] | None = None,
        on_notify: Callable[[bool], None] | None = None,
    ):
        super().__init__(CHARACTERISTIC_IFACE)
        self.uuid = uuid
        self.flags = flags
        self.value = value
        self.read_callback = read_callback
        self.write_callback = write_callback
        self.on_notify = on_notify
        self.notifying = False
        self._confirm_event: asyncio.Event | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    @dbus_property(access=PropertyAccess.READ)
    def UUID(self) -> "s":
        return self.uuid

    @dbus_property(access=PropertyAccess.READ)
    def Service(self) -> "o":
        return SERVICE

    @dbus_property(access=PropertyAccess.READ)
    def Flags(self) -> "as":
        return self.flags

    @dbus_property(access=PropertyAccess.READ)
    def Value(self) -> "ay":
        return self.value

    @method()
    def ReadValue(self, options: "a{sv}") -> "ay":
        if self.read_callback is not None:
            self.value = bytes(self.read_callback(options))
        return self.value

    @method()
    def WriteValue(self, value: "ay", options: "a{sv}"):
        data = _as_bytes(value)
        self.value = data
        if self.write_callback is not None:
            self.write_callback(data, options)

    @method()
    def StartNotify(self):
        self.notifying = True
        if self.on_notify is not None:
            self.on_notify(True)

    @method()
    def StopNotify(self):
        self.notifying = False
        if self.on_notify is not None:
            self.on_notify(False)

    @method()
    def Confirm(self):
        event = self._confirm_event
        if event is not None:
            event.set()

    def _event(self) -> asyncio.Event:
        if self._confirm_event is None:
            self._confirm_event = asyncio.Event()
            self._loop = asyncio.get_running_loop()
        return self._confirm_event

    def notify(self, value: bytes) -> None:
        self.value = bytes(value)
        self.emit_properties_changed({"Value": self.value})

    def arm_confirm(self) -> None:
        self._event().clear()

    async def wait_confirm(self, timeout: float = 0.35) -> bool:
        event = self._event()
        try:
            await asyncio.wait_for(event.wait(), timeout)
            return True
        except asyncio.TimeoutError:
            return False


class Service(ServiceInterface):
    def __init__(self):
        super().__init__(SERVICE_IFACE)

    @dbus_property(access=PropertyAccess.READ)
    def UUID(self) -> "s":
        return SERVICE_UUID

    @dbus_property(access=PropertyAccess.READ)
    def Primary(self) -> "b":
        return True

    @dbus_property(access=PropertyAccess.READ)
    def Includes(self) -> "ao":
        return []


class Application(ServiceInterface):
    def __init__(self, service: Service, characteristics: list[tuple[str, Characteristic]]):
        super().__init__("org.freedesktop.DBus.ObjectManager")
        self.service = service
        self.characteristics = characteristics

    @method()
    def GetManagedObjects(self) -> "a{oa{sa{sv}}}":
        objects: dict = {
            SERVICE: {
                SERVICE_IFACE: {
                    "UUID": Variant("s", SERVICE_UUID),
                    "Primary": Variant("b", True),
                    "Includes": Variant("ao", []),
                }
            }
        }
        for path, characteristic in self.characteristics:
            objects[path] = {
                CHARACTERISTIC_IFACE: {
                    "UUID": Variant("s", characteristic.uuid),
                    "Service": Variant("o", SERVICE),
                    "Flags": Variant("as", list(characteristic.flags)),
                    "Value": Variant("ay", characteristic.value),
                }
            }
        return objects


class Advertisement(ServiceInterface):
    def __init__(self):
        super().__init__("org.bluez.LEAdvertisement1")

    @dbus_property(access=PropertyAccess.READ)
    def Type(self) -> "s":
        return "peripheral"

    @dbus_property(access=PropertyAccess.READ)
    def ServiceUUIDs(self) -> "as":
        return [SERVICE_UUID]

    @dbus_property(access=PropertyAccess.READ)
    def LocalName(self) -> "s":
        return "MU300"

    @method()
    def Release(self):
        LOGGER.info("VoBLE advertisement released by BlueZ")


class VobleGatt:
    """Exposes the VoBLE GATT service and transports framed messages."""

    def __init__(
        self,
        *,
        capability: bytes = b"VoBLE/1;g711;control-auth-required",
        diagnostics: bytes = b"idle",
        on_pairing_write: Callable[[bytes, dict], None],
        on_control_write: Callable[[bytes, dict], None],
        on_audio_write: Callable[[bytes, dict], None],
        on_diagnostics_read: Callable[[], bytes] | None = None,
        on_control_notify: Callable[[bool], None] | None = None,
    ):
        self.capability = capability
        self.diagnostics = diagnostics
        self.on_pairing_write = on_pairing_write
        self.on_control_write = on_control_write
        self.on_audio_write = on_audio_write
        self.on_diagnostics_read = on_diagnostics_read
        self.on_control_notify = on_control_notify
        self.remote_mtu = 23
        self.remote_device = None
        self._message_ids = {MESSAGE_PAIRING: 0, MESSAGE_CONTROL: 0}
        self._locks = {MESSAGE_PAIRING: asyncio.Lock(), MESSAGE_CONTROL: asyncio.Lock()}
        self._loop: asyncio.AbstractEventLoop | None = None
        self._bus: MessageBus | None = None
        self._last_mtu_logged = 0

        def update_options(options: dict) -> None:
            mtu = _option(options, "mtu")
            if isinstance(mtu, int) and mtu >= 23:
                if mtu != self.remote_mtu:
                    LOGGER.info("VoBLE peer MTU is now %s", mtu)
                self.remote_mtu = mtu
            device = _option(options, "device")
            if isinstance(device, str):
                self.remote_device = device

        def pairing_cb(data: bytes, options: dict) -> None:
            update_options(options)
            self.on_pairing_write(data, options)

        def control_cb(data: bytes, options: dict) -> None:
            update_options(options)
            self.on_control_write(data, options)

        def audio_cb(data: bytes, options: dict) -> None:
            update_options(options)
            self.on_audio_write(data, options)

        def capability_read(_options: dict) -> bytes:
            update_options(_options)
            return self.capability

        def diagnostics_read(options: dict) -> bytes:
            update_options(options)
            return self.on_diagnostics_read() if self.on_diagnostics_read else self.diagnostics

        def notify_logger(name: str):
            def callback(state: bool) -> None:
                LOGGER.info("VoBLE GATT %s %s", name, "subscribed" if state else "unsubscribed")
                if name == "control_tx" and not state:
                    self.remote_mtu = 23
                    self.remote_device = None
                    LOGGER.info("VoBLE peer MTU reset after control-channel loss")
                if name == "control_tx" and self.on_control_notify is not None:
                    self.on_control_notify(state)

            return callback

        self.service = Service()
        self.characteristics = [
            ("capability", Characteristic(CAPABILITY_UUID, ["read", "notify"], value=capability, read_callback=capability_read)),
            (
                "pairing",
                Characteristic(
                    PAIRING_UUID,
                    ["write", "indicate"],
                    write_callback=pairing_cb,
                    on_notify=notify_logger("pairing"),
                ),
            ),
            ("control_rx", Characteristic(CONTROL_RX_UUID, ["write"], write_callback=control_cb)),
            (
                "control_tx",
                Characteristic(
                    CONTROL_TX_UUID, ["indicate"], on_notify=notify_logger("control_tx")
                ),
            ),
            ("audio_uplink", Characteristic(AUDIO_UPLINK_UUID, ["write-without-response"], write_callback=audio_cb)),
            (
                "audio_downlink",
                Characteristic(
                    AUDIO_DOWNLINK_UUID, ["notify"], on_notify=notify_logger("audio_downlink")
                ),
            ),
            (
                "diagnostics",
                Characteristic(
                    DIAGNOSTICS_UUID,
                    ["read", "notify"],
                    value=diagnostics,
                    read_callback=diagnostics_read,
                    on_notify=notify_logger("diagnostics"),
                ),
            ),
        ]
        self.by_name = {name: char for name, char in self.characteristics}
        self.application = Application(
            self.service,
            [(f"{SERVICE}/char{index}", char) for index, (_, char) in enumerate(self.characteristics)],
        )
        self.paths = {
            name: f"{SERVICE}/char{index}"
            for index, (name, _) in enumerate(self.characteristics)
        }
        self.advertisement = Advertisement()

    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
        self._bus = bus
        bus.export(APP, self.application)
        bus.export(SERVICE, self.service)
        for name, char in self.characteristics:
            bus.export(self.paths[name], char)
        bus.export(ADVERTISEMENT, self.advertisement)
        introspection = await bus.introspect(BLUEZ, ADAPTER)
        adapter = bus.get_proxy_object(BLUEZ, ADAPTER, introspection)
        manager = adapter.get_interface("org.bluez.GattManager1")
        await manager.call_register_application(APP, {})
        advertising = adapter.get_interface("org.bluez.LEAdvertisingManager1")
        try:
            await advertising.call_register_advertisement(ADVERTISEMENT, {})
        except Exception:
            LOGGER.exception("failed to register VoBLE advertisement")
            raise
        LOGGER.info(
            "VoBLE GATT registered: service=%s advertisement=%s name=MU300",
            SERVICE_UUID,
            ADVERTISEMENT,
        )

    @property
    def packet_length(self) -> int:
        # ATT notification/indication payload is MTU-3.  The parser's frame
        # header is counted inside that payload.
        return max(20, min(512, self.remote_mtu - 3))

    async def send_message(self, kind: str, payload: bytes) -> bool:
        """Send one framed pairing/control message as indications."""
        if kind not in ("pairing", "control_tx"):
            raise ValueError("message kind must be pairing or control_tx")
        message_type = MESSAGE_PAIRING if kind == "pairing" else MESSAGE_CONTROL
        characteristic = self.by_name[kind]
        # Do not drop on the app-side StartNotify flag: BlueZ's CCCD write is
        # asynchronous and the iPhone may start pairing immediately after its
        # CCCD is active but before this process receives StartNotify.  BlueZ
        # filters notifications/indications by the real CCCD state.
        async with self._locks[message_type]:
            self._message_ids[message_type] = (self._message_ids[message_type] + 1) & 0xFFFF
            message_id = self._message_ids[message_type]
            fragments = encode_message_fragments(payload, message_type, message_id, self.packet_length)
            for fragment in fragments:
                characteristic.arm_confirm()
                characteristic.notify(fragment)
                confirmed = await characteristic.wait_confirm(0.35)
                if not confirmed:
                    # BlueZ normally calls Confirm() for an acknowledged
                    # indication. Keep a bounded fallback for a broken/
                    # older stack so the messages still make progress.
                    LOGGER.info("VoBLE indication not confirmed within timeout")
            return True

    def notify_audio(self, fragments: list[bytes]) -> None:
        characteristic = self.by_name["audio_downlink"]
        if not characteristic.notifying:
            return
        for fragment in fragments:
            characteristic.notify(fragment)

    def update_diagnostics(self, value: bytes) -> None:
        char = self.by_name["diagnostics"]
        if char.notifying:
            char.notify(value)

    def close(self) -> None:
        if self._bus is not None:
            try:
                self._bus.disconnect()
            except Exception:
                pass
            self._bus = None
