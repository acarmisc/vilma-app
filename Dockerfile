# syntax=docker/dockerfile:1
FROM python:3.12-slim-bookworm
LABEL org.opencontainers.image.source="https://github.com/acarmisc/vilma-app"
# publish hint: docker buildx build --platform linux/amd64,linux/arm64 -t ghcr.io/acarmisc/vilma-app:latest --push .

RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg=7:6* \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# deps layer cached separately from src
COPY pyproject.toml uv.lock* README.md ./
RUN pip install --no-cache-dir -e .

COPY src/ src/

RUN useradd -m vilma && mkdir -p /data && chown -R vilma:vilma /app /data
USER vilma

EXPOSE 8765
ENV VILMA_DATA_DIR=/data VILMA_HOST=0.0.0.0 VILMA_PORT=8765
VOLUME ["/data"]

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8765/healthz', timeout=3).read()"

CMD ["vilma", "serve"]
