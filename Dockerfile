FROM python:3.13-slim-bookworm

WORKDIR /app

# Install system dependencies (git for uv git deps; ffmpeg + fonts-dejavu-core for circle_frame)
RUN apt-get update && \
    apt-get install -y --no-install-recommends ca-certificates curl ffmpeg fonts-dejavu-core git && \
    rm -rf /var/lib/apt/lists/* && \
    pip install --no-cache-dir uv

# Copy project files
COPY . .

# Install runtime dependencies from uv.lock
RUN uv sync --frozen --no-group dev --no-group test --no-group docs

# Ensure vendored tg_kit is also importable from /app root
COPY app/tg_kit ./tg_kit

# Run the bot
CMD ["uv", "run", "--no-sync", "python", "run.py"]
