FROM python:3.13-slim AS install
WORKDIR /build
COPY pyproject.toml uv.lock ./
COPY src/canfar_auth_gateway/ src/canfar_auth_gateway/
RUN python -m pip install --no-cache-dir uv==0.12.18 && \
    UV_PROJECT_ENVIRONMENT=/opt/diag uv sync --frozen --no-dev --no-editable --no-python-downloads

FROM python:3.13-slim
COPY --from=install /opt/diag /opt/diag
COPY diagnostic/app.py diagnostic/index.html diagnostic/diagnostic.js /app/
RUN chmod 0755 /app && chmod 0444 /app/*
USER 65534:65534
EXPOSE 5000
ENTRYPOINT ["/opt/diag/bin/python", "-I", "-B", "/app/app.py"]
