#!/bin/sh
# Example for a contributed session only. Requires a trusted ingress and isolated origin.
set -eu
exec /opt/canfar-auth-gateway/venv/bin/python -I -m canfar_auth_gateway -- \
    ttyd -i '{socket}' -W -w "$HOME" -- \
    tmux -L "contrib-${skaha_sessionid}" new-session -A -s work
