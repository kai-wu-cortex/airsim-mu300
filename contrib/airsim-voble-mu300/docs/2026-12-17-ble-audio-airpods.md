# iPhone AirSIM BLE audio and AirPods compatibility findings

Date: 2026-12-17  
Device: U30 Air (MU300 / OpenWrt), AirSIM VoBLE gateway + iPhone AirSIM App  
Status: investigation notes for a later PR; temporary device changes called out below

## Summary

Two independent Bluetooth issues were mixed together on U30:

1. A repeated iPhone system pairing prompt and link drop was caused by BlueZ's
   `battery` plugin, which acted as a GATT client and read the **iPhone's** Battery
   Service. iOS required authentication, U30 could not pair (Pairable=no), and the
   link was torn down repeatedly. This was not a stale AirSIM bond.
2. With pure Bluetooth audio, AirPods connected to the iPhone make the call
   choppy. U30's BLE link is already at 2M PHY / 30 ms / 251-byte data length;
   AirPods add a second classic Bluetooth link (HFP/SCO) on the iPhone's single
   controller and the iPhone app's fixed 50 fps G.711 uplink no longer gets
   through. VoWLAN+VoBLE is smooth with AirPods.

## Evidence

### 1. The system pairing loop is BlueZ reading the iPhone battery

An HCI capture while the iPhone showed "MU300 wants to pair with your iPhone"
showed the following sequence:

- U30 as a GATT client discovers the iPhone's GATT server (Apple services,
  Battery Service 0x180F, Current Time 0x1805, vendor services).
- U30 reads handle `0x0051` (Battery Level) and the iPhone replies
  `Insufficient authentication (5)`.
- U30 sends `SMP: Security Request (0x0b, auth req 0x29)`.
- iPhone sends `SMP: Pairing Request (0x01, KeyboardDisplay, Bonding, No MITM)`.
- U30 replies `SMP: Pairing Failed (0x05)` with reason `0x05`,
  `Pairing Not Supported` (Pairable was off).
- iOS repeats the system prompt and drops the BLE link.

This was reproduced with the iPhone and the U30 link, not with the VoWLAN path.
Disabling BlueZ's battery plugin with `bluetoothd -n -P battery` stopped the
GATT-client battery reads; after the next connection the AirSIM app-level
pairing succeeded and the link stayed up without any new `auth failed` or system
pairing prompt.

Other findings that ruled out earlier hypotheses:

- U30 already used 2M PHY at the time of the capture.
- Changing U30's public Bluetooth address did **not** stop the pairing request;
  the request was a fresh BlueZ battery-driven read each connection.
- AirSIM App's `CBConnectPeripheralOptionEnableAutoReconnect` was suspected but
  was not the trigger; the HCI capture showed the battery read before the
  system SMP exchange.

### 2. U30 Bluetooth address change was diagnostic only

A temporary public address was set in `/etc/mu300/bluetooth.conf` to test a
stale iPhone bond hypothesis (`...:41` -> `...:42`) and U30 was rebooted. The
later HCI evidence showed the cause was the BlueZ battery plugin. The address
change did not fix the issue and must not be part of the final fix. Restore the
original generated address and the original AirSIM pairing state after the
battery-plugin fix is in place.

### 3. AirPods and pure Bluetooth audio

The U30's BLE link was tuned to the values currently accepted by the iPhone:

- PHY: 2M (verified with `LE Read PHY`, tx/rx 0x02)
- connection interval: 30 ms (iPhone rejects 15 ms requests)
- data length: 251 octets
- AirSIM G.711 audio: 20 ms frames, 160 bytes compressed per direction, 50 fps

When AirPods are connected to the iPhone in pure Bluetooth mode:

- U30 audio counters showed many missing uplink frames and inserted silence
  frames (for example, 2816 received uplink frames and 1776 silence ticks in the
  aggregated test run; earlier 1M/30ms calls showed roughly half the uplink
  frames arriving).
- The same calls over VoWLAN+VoBLE are smooth (tested by the user).
- Without AirPods (iPhone speaker), the 2M pure-Bluetooth path is smooth.

The iPhone has one Bluetooth controller. AirPods in a call use a classic
Bluetooth HFP/SCO link; the AirSIM call additionally uses U30 BLE audio. Both
compete for the same radio slots. U30 cannot change the iPhone app's fixed
50 fps G.711 sender. This is an iPhone/app audio-profile limitation, not a U30
cellular/PCM audio failure.

## Current U30 state after cleanup

- `bluetoothd` runs with `-P battery` (disables the BlueZ GATT battery client).
- U30's BLE battery GATT service (`mu300-bt-battery`) remains disabled.
- U30's HFP profile was restored for the active phone connection. An
  `airsim-hfp-guard` service polls the local AirSIM call state and stops HFP
  while an AirSIM call is active, then restarts it after the call, so HFP does
  not steal the AirSIM CallKit audio route.
- `Pairable=no` in normal operation; a pairing window enables classic pairing
  for a new phone.
- `mu300-bt-autoconnect` is enabled and actively reconnects paired phones. The
  U30 currently auto-connects HFP to the paired Android phone.
- A helper service `mu300-bt-phy` requests 2M PHY and 251-byte data length for
  new LE connections.
- `/usr/libexec/mu300-bt-pan` and `/etc/init.d/mu300-bt-pan` register the BlueZ
  `org.bluez.NetworkServer1` NAP service on adapter `/org/bluez/hci0` using
  bridge `br-lan`. Android can use it as a Bluetooth PAN uplink; the Android
  runtime connection test is pending.
- The temporary public-address experiment was reverted: the controller is back
  on its original generated address. The AirSIM VoBLE pairing store was reset
  for a fresh pairing at the original identity.
- The iPhone HFP pairing and AirSIM app-level pairing need to be established
  once at the restored identity.

## Follow-up feature questions

### U30 battery display

The U30 HFP profile already contains Apple HFP battery reporting
(`AT+XAPL`, `AT+IPHONEACCEV`); with HFP restored it reports the U30 battery in
ten steps to the paired audio gateway. The AirSIM App already receives the U30
battery through the `device_info` metadata (`read_battery` in the VoBLE
gateway). The BLE Battery Service (`0x180F`) can be re-enabled separately, but
that adds a standard GATT service and needs a fresh iOS display test.

Phones can also report notification/battery; which side should display which
battery needs to be specified before implementing a new path.

### Bluetooth internet (PAN) as a hotspot backup

The U30 kernel has `CONFIG_BT_BNEP=y`, `CONFIG_BRIDGE=y` and netfilter; BlueZ
contains the network/bnep plugin. The Android side is now implemented:

- `/usr/libexec/mu300-bt-pan` registers the BlueZ NAP server on
  `/org/bluez/hci0` with bridge `br-lan`, keeping the D-Bus client alive because
  BlueZ unregisters the NAP on client disconnect.
- The daemon reconnects if the system bus/BlueZ restarts and the init service
  `/etc/init.d/mu300-bt-pan` is enabled at boot.
- Android can select “Internet access” for the paired MU300 and use the normal
  br-lan DHCP/NAT path. The U30 path is registered. The first Android test
  connected BNEP0 to br-lan and obtained DHCP lease 192.168.78.213, but the
  phone did not reach 192.168.78.1 or the internet. U30-side checks showed the
  bridge port forwarding, the lease, and the U30 gateway reachable; the phone
  was also holding a Wi-Fi lease, so the phone's default network and DHCP
  gateway need to be verified. The installer now adds explicit LAN DHCP options
  3/6 (gateway 192.168.78.1, DNS 192.168.78.1), and the phone must renew its
  lease (toggle Internet access or reconnect Bluetooth PAN). A BlueZ
  `RequestAuthorization`/`AuthorizeService` agent timeout was also observed; an
  auto-authorizing agent now answers those requests.
- This is intentionally on `br-lan`, so if the Wi-Fi AP fails but the LAN
  bridge/DHCP remains, Bluetooth PAN still has DHCP and internet. If the whole
  br-lan/dnsmasq stack fails, a dedicated PAN bridge would be needed.

iPhone still cannot use a generic Bluetooth PAN client for system internet /
APNs. iOS's PAN support is used for Personal Hotspot (iPhone as the provider)
and specific peer scenarios; third-party apps cannot create a PAN client via
CoreBluetooth. So the iPhone cannot use the U30 as a generic Bluetooth
internet uplink. The required app-level BLE notification/call fallback is
written up for the AirSIM iPhone developers in
`airsim-client/docs/2026-12-17-iphone-bluetooth-only-fallback.md` (not part of
this U30 repo).

## Service page backend fix

The Services > MU300 Bluetooth page controls all failed because
`/usr/libexec/rpcd/mu300-bt` was installed without the executable bit. `rpcd`
only loads executable objects, so `ubus list` had no `mu300-bt` object and every
read/write returned `Not found`. Making the file mode 755 and restarting `rpcd`
restored the object; the ACL read/write paths were then verified through the
LuCI session (`status`, plus a harmless invalid `hfp` action to test write).

The page was rebuilt on the battery plugin's `mu300.common` cards/KPI/controls
design, with the U30 battery gauge in the hero, connected/paired and BT-PAN/HFP
counts, a live Bluetooth PAN download/upload speed card with a two-minute
history chart, compact slider switches for auto-connect/HFP/Android PAN/BLE
battery with immediate visual feedback and RPC error notifications, and remove/re-pair guidance. It polls status every 1 second, with queued refreshes and a request timeout; the
pairing window has a live 1-second countdown and opening a new window replaces
any older timer. The speed counters come from `/sys/class/net/bnep*/statistics`; the chart history is
per-page-session. The service page's RPC file and the new helpers are tracked
with executable modes in the Bluetooth plugin installer.

## Needed work for AirPods in pure Bluetooth mode

A U30-only fix cannot lower the iPhone app's uplink rate. A future App Store
release needs to reduce the BLE audio profile and improve buffering:

- Combine two 20 ms G.711 frames into one 40 ms audio packet (25 packets/s
  instead of 50), or use a low-bitrate codec such as ADPCM around 32 kbps.
- Increase the iPhone jitter buffer and playback lookahead (the current target
  is about 4 x 20 ms).
- Ideally expose a mode that detects an AirPods/HFP route and chooses the lower
  rate, or use VoWLAN media while keeping BLE only for control.

A U30 gateway counterpart would need a capability/version negotiation and a
fallback to current 20 ms G.711 for older app versions.

VoWLAN+VoBLE already provides a smooth AirPods path and can be recommended as
the immediate workaround. App-side UI fixes cannot be delivered from U30.

## Suggested PR split

1. **U30 Bluetooth adaptation**
   - Exclude the BlueZ `battery` plugin when AirSIM BLE is exposed to iOS, or
     otherwise prevent U30 from acting as a GATT client against the iPhone's
     Battery Service.
   - Add the automatic 2M PHY / data-length helper for LE audio.
   - Keep standard HFP/BLE-battery GATT services optional while AirSIM audio is
     used; document the intentional `Pairable=no`.
2. **AirSIM app (future App Store release)**
   - 40 ms / 25 fps aggregation or lower-rate codec, larger jitter/playback
     buffers, AirPods-aware audio profile selection.
   - UI fixes noted during VoWLAN testing.
3. **Documentation**
   - Add this note and a test matrix for pure BLE with AirPods, no AirPods, and
     VoWLAN+VoBLE with AirPods.

## Reproduction notes

- Capture HCI on U30 with `hcidump -Xt` while the iPhone connects.
- Look for U30 ATT service discovery against the iPhone, the read of Battery
  Level handle `0x0051`, `Insufficient authentication`, and the SMP exchange.
- Use `hcitool con` / `LE Read PHY` to verify the U30 link is 2M/30 ms.
- Compare U30 AirSIM `audio.received_uplink_frames`, `dropped_uplink_frames`,
  `silence_frames`, and `downlink_frames` with AirPods connected and disconnected.
