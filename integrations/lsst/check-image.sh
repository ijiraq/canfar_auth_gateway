#!/bin/bash
# Run only against a disposable pilot image. Never attach a volume from a session.
set -euo pipefail
image=${1:?supply local image tag}
here=$(cd "$(dirname "$0")" && pwd -P)
defaults=$(docker image inspect --format '{{json .Config.Entrypoint}} {{json .Config.Cmd}} {{.Config.WorkingDir}}' "$image")
[[ "$defaults" == '["/skaha/startup.sh"] ["/skaha/webterm.sh"] /' ]] || {
    echo 'Unexpected image startup configuration' >&2
    exit 1
}
docker run --rm --network none --user 65534:65534 -e HOME=/tmp -e USER=nobody \
    --mount "type=bind,source=$here/smoke.py,target=/tmp/smoke.py,readonly" \
    "$image" /opt/canfar-auth-gateway/venv/bin/python -I /tmp/smoke.py
