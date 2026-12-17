#!/bin/sh
set -eu
/etc/init.d/airsim-voble stop >/dev/null 2>&1 || true
/etc/init.d/airsim-voble disable >/dev/null 2>&1 || true
rm -f /etc/init.d/airsim-voble /usr/libexec/airsim-voble /usr/libexec/airsim-voble-reset
rm -rf /usr/lib/airsim-voble
rm -f /run/airsim-voble-sas /run/airsim-voble-status.json
echo "AirSIM VoBLE gateway removed. Pairing data under /etc/airsim-voble is preserved."
