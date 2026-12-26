#!/bin/bash
set -euo pipefail
image=${1:?supply the candidate image}
cid=$(docker run -d --network none --read-only --tmpfs /tmp:rw,noexec,nosuid,nodev,size=4m --cap-drop ALL --user 12345:12345 \
    -e skaha_sessionid=diagtest -e skaha_username=fixture-owner "$image")
trap 'docker rm -f "$cid" >/dev/null' EXIT
if ! docker exec -i "$cid" /opt/diag/bin/python -I -B - < diagnostic/check.py; then
    # Isolated test container only, with no host mounts, login credentials or network.
    docker inspect --format '{{.State.Status}} {{.State.ExitCode}}' "$cid"
    docker logs "$cid" 2>&1 | tail -25
    exit 1
fi
if [[ -n "$(docker logs "$cid" 2>&1)" ]]; then
    echo "Unexpected application log output" >&2
    exit 1
fi
