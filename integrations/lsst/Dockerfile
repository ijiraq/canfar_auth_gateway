# syntax=docker/dockerfile:1
# Build from the gateway project root. Use a reviewed CANFAR three-mode image.
ARG LSST_IMAGE
FROM ${LSST_IMAGE} AS base

FROM base AS install
WORKDIR /tmp/gateway-build
COPY pyproject.toml uv.lock ./
COPY src/canfar_auth_gateway/ src/canfar_auth_gateway/
# Reuse the stack interpreter for the venv, keeping its site-packages separate.
RUN /skaha/startup.sh /bin/bash -ec '\
    cd /tmp/gateway-build && command -v uv && \
    UV_PROJECT_ENVIRONMENT=/opt/canfar-auth-gateway/venv \
    uv sync --locked --no-python-downloads --no-dev --no-editable --python "$(command -v python)"'

FROM base AS pilot
COPY --from=install /opt/canfar-auth-gateway/venv /opt/canfar-auth-gateway/venv
COPY --chmod=755 integrations/lsst/webterm.sh /skaha/webterm.sh
RUN test -x /skaha/startup.sh && test -x /usr/bin/jupyter && \
    test -x /usr/local/bin/ttyd && test -x /usr/bin/tmux && \
    bash -n /skaha/webterm.sh && \
    /skaha/startup.sh /opt/canfar-auth-gateway/venv/bin/python -I -m canfar_auth_gateway --help
# Inherit the existing WORKDIR, ENTRYPOINT and CMD. No new public port.
