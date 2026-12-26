#!/bin/bash
set -euo pipefail
image=${1:?supply the candidate image}
cid=$(docker run -d --network none --read-only --cap-drop ALL --user 12345:12345 \
    -e skaha_sessionid=diagtest "$image")
trap 'docker rm -f "$cid" >/dev/null' EXIT
docker exec -i "$cid" /opt/diag/bin/python -I -B - < diagnostic/check.py
if [[ -n "$(docker logs "$cid" 2>&1)" ]]; then
    echo "Unexpected application log output" >&2
    exit 1
fi
