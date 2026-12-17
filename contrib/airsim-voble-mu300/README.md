# AirSIM VoBLE gateway for ZTE U30 Air

This project adds the **AirSIM VoBLE** Bluetooth transport to the U30 Air
AirSIM Linux gateway.  The iPhone AirSIM app can discover the same AirSIM
device as a VoBLE peer, pair with it over BLE GATT, and (as the call/media
integration is completed) control calls and exchange G.711 audio without
Wi-Fi, Relay, or cloud registration.

## Current status

- BLE GATT service with the official VoBLE service and characteristic UUIDs.
- Application-level pairing: X25519, HKDF, six-digit SAS, reconnect tags and
  AES-256-GCM media keys compatible with the AirSIM iPhone/Android clients.
- Authenticated control envelopes and the `device_info` / `ping` commands.
- GATT advertisement while the existing battery service advertisement remains
  active.
- Call control mapping to the U30 AirSIM Agent (`/api/calls/*`), call-state
  events, and the local PCM (`127.0.0.1:7580`) encrypted G.711 media bridge.
  Real-world call and audio verification with the iPhone is still pending.

Pairing uses the AirSIM `agent-id` already known to the iPhone.  Pairing
confirmation is automatic on the U30 side (the iPhone still has to confirm the
six-digit SAS). The SAS is written to `/run/airsim-voble-sas` and logged.

## Install

Requirements on the U30:

```sh
apk add python3-dbus-fast python3-cryptography python3-codecs python3-idna
```

The AirSIM U30 installation must already have written
`/mnt/mu300-disk/extra/airsim/data/agent-id`.

```sh
tar czf - install.sh uninstall.sh etc usr | ssh root@u30 'tar xzf - -C /tmp && cd /tmp && sh install.sh'
```

The service is `airsim-voble` (procd). Logs appear in `logread`.

If the U30 credential is lost, an existing iPhone cannot be re-enrolled with
its old reconnect key. Clear both sides explicitly:

```sh
/usr/libexec/airsim-voble-reset
```

Then clear the saved VoBLE credential in the iPhone AirSIM Bluetooth pairing
screen (or use its "清除本机旧凭据并重新扫描" action) and pair again.

## iPhone test flow

1. Pair the same AirSIM MU300 identity once through
   `AirSIM > settings > connection mode > Bluetooth (or VoWLAN+VoBLE) >
   add Bluetooth device`. The advertised peer appears as `MU300`; confirm the
   six-digit SAS shown by the iPhone. The U30 accepts automatically and records
   the pairing under `/etc/airsim-voble/pairings.json`.
2. Select the `Bluetooth` mode for a call without Wi-Fi or Relay.
3. Dial from AirSIM. The bridge maps dial/answer/reject/end/DTMF to the local
   AirSIM call API and starts the encrypted G.711 stream after the call becomes
   active. Incoming cellular calls are reported as `call_state incoming`.
4. `call_generation` is persisted in `/etc/airsim-voble/call-generation`;
   `/run/airsim-voble-status.json` shows the current call and media state.

The U30 HFP profile and the VoBLE service can be connected at the same time.
If iOS routes the call audio to the U30 as a Bluetooth headset, the iPhone's
VoBLE engine is not using its own microphone/speaker path. In that case choose
the iPhone audio route (speaker) or suspend the HFP service for the test; the
VoBLE stream itself uses the iPhone's built-in audio path and the GATT media
characteristics.

## Tests

On the device, with `python3-unittest` and `python3-cryptography` installed:

```sh
PYTHONPATH=usr/lib/airsim-voble python3 -m unittest discover -s tests -v
```

The suite covers the iOS pairing test vector, control-envelope authentication,
address-replay checks, G.711/AES-GCM media frames, and simulated call flows
against a fake AirSIM Agent.

## Protocol reference

- [AirSIM VoBLE design](https://github.com/kai-wu-cortex/AirSIM/blob/main/docs/superpowers/specs/2026-10-12-voble-bluetooth-call-design.md)
- Service UUID: `7e57a000-7a17-4d9f-9a3c-41a17b1e0001`
- Codec: G.711 μ-law, 8 kHz mono, 20 ms frames (160 bytes)
- Control and media use HS256-style authenticated envelopes and AES-256-GCM
  media frames as implemented by the AirSIM clients.
