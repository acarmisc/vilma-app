FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY pyproject.toml uv.lock* README.md ./
COPY src/ src/
RUN pip install --no-cache-dir -e .
EXPOSE 8765
VOLUME ["/data"]
ENV VILMA_DATA_DIR=/data VILMA_HOST=0.0.0.0 VILMA_PORT=8765
CMD ["vilma", "serve"]
