# LSST contributed WebTerm pilot

The [Dockerfile](Dockerfile) takes an existing CANFAR LSST image by digest,
installs the locked gateway in a separate virtual environment, and replaces
`/skaha/webterm.sh`. It inherits the notebook wrapper, headless path, working
directory, entrypoint and default command. The existing production build in
`scicon` is independent of this pilot.

For a contributed session, the existing startup script initializes the stack.
[webterm.sh](webterm.sh) launches the gateway on port 5000. It starts ttyd
on a private Unix socket with the usual `lsst-webterm` tmux server and
`lsst` session. Only the gateway checks the browser Origin. The backend
receives no assertion header or browser credentials.

**A successful image check proves the local proxy path only.** The existing
CANFAR login flow has yet to be confirmed against the
[identity contract and browser isolation requirements](../../README.md#required-trust-boundary).
Do not label this image for contributed access on a shared origin.

## Build and test on GitHub

Use a reviewed digest of the three-mode `images.canfar.net/lsst/sciplat-lab`
image containing the Skaha startup scripts, ttyd 1.7.7, tmux, uv and Python 3.11+.
Use the digest shown for the desired build in Harbor, including `sha256:`.
The upstream `lsstsqre/sciplat-lab` image lacks the CANFAR customizations.

Once this project has a GitHub home, run the manual
[Check LSST gateway pilot](../../.github/workflows/lsst-pilot.yml) workflow
from its default branch with that digest. The runner needs enough free space
to unpack the LSST image and anonymous pull access to the base image.
There is no registry login, publication, upload, or automatic trigger.
The test image is discarded with the runner.

For equivalent checks on a Docker host, run from the project root with
`BASE_DIGEST` set to the reviewed digest.

```bash
docker build --platform linux/amd64 \
    --build-arg "LSST_IMAGE=images.canfar.net/lsst/sciplat-lab@${BASE_DIGEST:?}" \
    -f integrations/lsst/Dockerfile -t local/lsst-gateway:pilot .
bash integrations/lsst/check-image.sh local/lsst-gateway:pilot
```

[check-image.sh](check-image.sh) inspects the inherited defaults and runs
[smoke.py](smoke.py) in an unprivileged container with networking disabled.
It mounts only the test script, publishes no ports and uses a temporary home.
The check generates a temporary issuer in memory, confirms startup fails
without its public key and verifies 401 for anonymous requests, 403 for a
different user, and owner access to the terminal page and WebSocket. It checks
that tmux starts without sending commands to the shell. No CADC login is used.

For a lightweight local check with a reviewed ttyd binary, set
`TEST_TTYD` to its absolute path and run `uv run --frozen pytest -q`.
The ttyd test runs only `/bin/cat` on a private socket, with the mock
browser and proxy on loopback. This test does not run the LSST image.

## Before any CANFAR launch

1. Confirm the authenticated identity source with the platform operator.
   Obtain the issuer identifier, public key and session audience format.
   Confirm that the ingress validates CADC identity and replaces client
   assertions on both HTTP and WebSocket requests. A login redirect alone
   cannot supply the signed assertion this pilot expects.
2. Confirm isolation from unrelated applications sharing the workload host
   and restrict network access to the trusted ingress. Test the integration
   with a harmless page before enabling the writable terminal.
3. Supply the gateway settings from the platform at runtime. Leave private
   signing keys at the issuer. Check actual owner, wrong-user, expiry,
   reconnection and logout behaviour in staging.
4. Only after review, publish under a separate candidate tag. Verify the
   notebook and headless launch paths before considering production rollout.
