# ZTE F50Pro (MU3356 / ums9632) OpenWrt Opt-In Support Pack

Opt-in hardware glue and `AIRSIM_VOICE_CAPTURE=1` audio support for running AirSIM (`airsim-mu300d`) natively on **ZTE F50Pro** (`MU3356`, board `ums9632_1h10_mbb`) under OpenWrt with a `6.6.98` GKI kernel (`sprdphone` ALSA driver).

> **Note:** No proprietary kernel modules, DSP firmware blobs, or compiled binaries are included in this directory. On kernels without ALSA/`sprdphone` support (such as `6.12` builds with `CONFIG_SOUND` unset), this setup provides call control and SMS only without call audio.

## 1. Device Profile

- **Device / SoC**: ZTE F50Pro (`MU3356`), Unisoc `ums9632` (6x Cortex-A55 + 2x Cortex-A76, `aarch64`)
- **System / Kernel**: OpenWrt `25.12.5` booted natively on `slot _b` with `6.6.98-android15-8-mu5358-4k` (stock Android 15 preserved on `slot _a` for fallback)
- **Control Path**: `/usr/bin/mu300-at` -> `/opt/mu300/bin/mu300-at` -> `mu300-atd` (single-owner AT daemon)
- **Media Path** (`sprdphone` sound card `0`):
  - **Voice Scene Anchor**: `FE_ST_VOICE` (`hw:0,2`, `pcmC0D2c` + `pcmC0D2p`) opened via `pcmhost-voice` (`8000 Hz`, `1ch`, `S16_LE`, `period_size=160`, `periods=2`) alongside stock `<handset>`, `<MainMic>`, and `<codec_c>` ALSA mixer routes in `mu300-voice`
  - **Downlink Capture**: `FE_ST_VOICE_C` (`hw:0,9`, `8000 Hz`, `1ch`, `S16_LE`, `period_size=160`, `buffer_size=960`, `320 B` per 20 ms frame) selected via `AIRSIM_VOICE_CAPTURE=1`
  - **Uplink Playback**: `FE_ST_VOICE_PCM_P` (`hw:0,18`, `16000 Hz`, `1ch`, `S16_LE`, `period_size=320`, `buffer_size=1920`, upsampled from 8 kHz by `internal/audio`)

## 2. Why `AIRSIM_VOICE_CAPTURE=1` (`FE_ST_VOICE_C`) Is Needed

On Unisoc `ums9632` with GKI `6.6.98` (`sprdphone`), default `FE_ST_DUMP` (`48000 Hz`, `2ch`) does not carry clean VoNR cellular voice downlink without intrusive dump toggles, whereas `FE_ST_VOICE_C` (`hw:0,9`) provides a direct `8000 Hz` mono cellular downlink capture endpoint once the `FE_ST_VOICE` scene and `<handset>` + `<MainMic>` + `<codec_c>` routes are active.

Setting `AIRSIM_VOICE_CAPTURE=1`:
1. Makes `audio.ParseDevices` validate `FE_ST_VOICE_C` instead of `FE_ST_DUMP`.
2. Makes `Devices.CaptureCommand` run `arecord` directly at `8000 Hz`, `1ch`, `S16_LE` (`320 B` / 20 ms), bypassing the 48 kHz-to-8 kHz `Downsampler`.
3. Leaves existing MU300 / U30 Air behavior (`AIRSIM_VOICE_CAPTURE` unset) completely unchanged.

In `mu300-voice`, `audiocp_boot/{stop,start}` is **never** called because AGDSP is already booted by firmware (`audiocp_boot/status == 7 7 0`). Instead, `f50pro-gki-audio.init` triggers `"Audio Structure Profile Update"`, `"DSP VBC Profile Update"`, and `"CVS Profile Update"` once `sprdphone` registers.

## 3. Adaptation Status (`HARDWARE_ADAPTATION.md` §7)

| Stage | Scope | Status | Notes |
| --- | --- | --- | --- |
| A | Read-only hardware, ALSA card, AT path inventory | **PASS** | `sprdphone` card `0`, `FE_ST_VOICE` `hw:0,2`, `FE_ST_VOICE_C` `hw:0,9`, `FE_ST_VOICE_PCM_P` `hw:0,18`, `audiocp_boot/status` `7 7 0` |
| B | Unit tests (`go test -race ./...`, `go vet ./...`) | **PASS** | Covers default 48 kHz path preservation + `AIRSIM_VOICE_CAPTURE=1` parsing/capture & 8 kHz early-media passthrough |
| C | Single-SIM outgoing dial, incoming ring, targeted hangup | **PASS** | Verified on F50Pro OpenWrt (`6.6.98`, single SIM VoNR) |
| D | Idle/local `AIRSIMPCM1` audio pipe & ALSA self-test | **PASS** | Verified 20 ms 320 B bidirectional PCM framing |
| E | Real single-SIM VoNR bidirectional voice call with AirSIM iOS | **PASS** | Verified intelligible uplink + downlink audio on carrier call (`+C5GREG: 0,1`, `+CAVIMS: 1`) |
| F | Multi-call / call waiting / reconnect edge cases | **NOT TESTED** | — |
| G | 30-min call soak / automated upgrade-uninstall cycle | **PARTIAL** | Boot persistence & reboot verified; 30-min soak & APK lifecycle not tested |
| H | APK packaging integration for F50Pro variant | **OUT OF SCOPE** | Delivered as opt-in files; DSDS (dual-SIM) is explicitly out of scope |

## 4. Files Included

| File | Target Path on F50Pro OpenWrt | Purpose |
| --- | --- | --- |
| `mu300-at` | `/usr/bin/mu300-at` | Translates `mu300-at -t N -` stdin mode to `/opt/mu300/bin/mu300-at` and supplements missing `AT+CNUM` from matching IMSI slot in `mu300dash status` |
| `pcmhost-voice` | `/usr/bin/pcmhost-voice` | Opens `FE_ST_VOICE` capture + playback via raw ALSA ioctls (`period_size=160, periods=2`) to keep the DSP voice scene active |
| `mu300-voice` | `/usr/bin/mu300-voice` | Loads mixer profiles on first run and configures `<handset>` + `<MainMic>` + `<codec_c>` routes + `pcmhost-voice` (delegates to `/opt/mu300/bin/mu300-voice` on non-`6.6.98-*` kernels) |
| `airsim.init` | `/etc/init.d/airsim` | `procd` service wrapper setting `AIRSIM_VOICE_CAPTURE=1` on `6.6.98-*` kernels |
| `f50pro-gki-audio.init` | `/etc/init.d/f50pro-gki-audio` | Reference boot script (`START=90`) to insmod user-supplied GKI audio modules from `/lib/f50pro-gki/audio/` and update DSP profiles |

## 5. Recovery

- If booting OpenWrt on `slot _b` fails 5 times or you need stock firmware, switch back to Android on `slot _a` via `/opt/mu300/bin/mu300-next-boot android && reboot`.
- Disable AirSIM without modifying firmware partitions: `/etc/init.d/airsim stop && uci set airsim.main.enabled='0' && uci commit airsim`.
