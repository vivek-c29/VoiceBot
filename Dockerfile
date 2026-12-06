# Presale voicebot worker. No secrets are baked into the image: pass them at
# run time with `docker run --env-file .env ...` (see docs/DEPLOYMENT.md).
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

# Run as a normal user, not root.
RUN useradd --create-home --uid 1000 voicebot
WORKDIR /app

# Install dependencies first so Docker can cache this layer.
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY config ./config
COPY src ./src
COPY scripts ./scripts

# Call logs are written here; mount a volume to keep them (see DEPLOYMENT.md).
RUN mkdir -p /app/logs && chown -R voicebot:voicebot /app
USER voicebot

# Production worker: connects to LiveKit Cloud and waits for rooms.
# Not interactive, so `console` mode does not apply inside a container.
CMD ["python", "src/main.py", "start"]
