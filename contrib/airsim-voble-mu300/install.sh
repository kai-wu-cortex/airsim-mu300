#!/bin/sh
set -eu
cd "$(dirname "$0")"
test "$(id -u)" = 0
test -e /mnt/mu300-disk/extra/airsim/data/agent-id || {
	echo "AirSIM agent identity is missing; install AirSIM first." >&2
	exit 1
}
python3 -c 'import dbus_fast' 2>/dev/null || {
	echo "Install dependency with: apk add python3-dbus-fast" >&2
	exit 1
}
python3 -c 'import cryptography' 2>/dev/null || {
	echo "Install dependency with: apk add python3-cryptography" >&2
	exit 1
}
python3 -c 'import encodings.idna' 2>/dev/null || {
	echo "Install dependency with: apk add python3-codecs python3-idna" >&2
	exit 1
}
mkdir -p /usr/lib/airsim-voble /usr/libexec /etc/airsim-voble
cp usr/lib/airsim-voble/*.py /usr/lib/airsim-voble/
cp usr/libexec/airsim-voble /usr/libexec/airsim-voble
cp usr/libexec/airsim-voble-reset /usr/libexec/airsim-voble-reset
cp etc/init.d/airsim-voble /etc/init.d/airsim-voble
chmod 755 /usr/libexec/airsim-voble /usr/libexec/airsim-voble-reset /etc/init.d/airsim-voble
chmod 755 /usr/lib/airsim-voble
chmod 644 /usr/lib/airsim-voble/*.py
chmod 700 /etc/airsim-voble
/etc/init.d/airsim-voble enable
/etc/init.d/airsim-voble restart
echo "AirSIM VoBLE gateway installed. VoBLE advertisement is active when Bluetooth is powered."
