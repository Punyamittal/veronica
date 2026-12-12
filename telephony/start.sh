#!/bin/sh
# Fill in the password and address, then run Asterisk in the foreground.
set -e
: "${SIP_PASSWORD:?}" "${IVR_BIND_IP:?}"
sed -i "s|@PASSWORD@|$SIP_PASSWORD|; s|@ADDRESS@|$IVR_BIND_IP|" /etc/asterisk/pjsip.conf
mkdir -p /oncall/sounds /oncall/recordings
exec asterisk -f -vvv
