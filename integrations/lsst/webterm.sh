#!/bin/bash
# Called only by the contributed default of /skaha/startup.sh.
if (( EUID == 0 )); then
    echo 'WebTerm requires an unprivileged session.' >&2
    exit 1
fi
unset RUNNING_INSIDE_JUPYTERLAB
export SHELL=/bin/bash
if [[ -z ${SETUP_LSST_DISTRIB:-} ]]; then
    setup lsst_distrib || exit 1
fi
set -eu
session_name="${skaha_sessionname:-$(hostname)}"

# The gateway checks the public Origin. ttyd serves only the private socket.
# Keep the gateway interpreter isolated from the science environment.
exec /opt/canfar-auth-gateway/venv/bin/python -I -m canfar_auth_gateway -- \
    /usr/local/bin/ttyd --writable --interface '{socket}' -w "$HOME" \
    -t "titleFixed=$session_name - LSST WebTerm" \
    -- /usr/bin/tmux -L lsst-webterm new-session -A -s lsst /bin/bash -i
