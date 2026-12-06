# Deployment guide

Three ways to run the bot. Only the first two were set up for this project. The cloud section is a guide only: **nothing was deployed to a cloud**, because it costs money and the project's rule is zero cost.

| Option | Status | Cost |
|---|---|---|
| Local (`dev` or `console`) | Tested by the owner | Free tiers only |
| Docker container | Dockerfile written; **built and run by the owner on 2026-12-07** | Free tiers only, plus your own machine |
| Cloud host | Guide only, not deployed | Hosting is not free in general |

In every case the voice rooms live on LiveKit Cloud (free Build plan). The bot is a worker that connects out to LiveKit, so it needs no open inbound port.

## 1. Local

See [SETUP.md](SETUP.md). In short:

```powershell
python src/main.py dev        # connects to LiveKit Cloud; join from the Agents Playground
python src/main.py console    # mic and speaker in the terminal
```

Keep the machine awake and online while evaluators connect. See [DEMO_ACCESS.md](DEMO_ACCESS.md).

## 2. Docker

The [Dockerfile](../Dockerfile) uses `python:3.12-slim`, installs the pinned requirements, copies only `config/`, `src/` and `scripts/`, and runs as a non-root user (`voicebot`). No secret is baked in: `.dockerignore` excludes `.env`, `logs/`, the eval clips and the assignment PDF.

Build and run (the owner runs these; they pull images and use your network):

```powershell
docker build -t presale-voicebot .
docker run --rm --env-file .env -v ${PWD}/logs:/app/logs presale-voicebot
```

- `--env-file .env` passes the keys at run time. They are not stored in the image.
- `-v ${PWD}/logs:/app/logs` keeps the call logs on your machine. On Linux the folder must be writable by user id 1000, for example `mkdir -p logs && sudo chown 1000 logs`.
- The container runs `python src/main.py start`, the production worker mode. `console` mode needs a microphone and does not apply in a container.
- Check it started: the log should print the LLM line and wait for jobs. Then join from the Playground.

**Verified:** the owner built the image and ran the container successfully on 2026-12-07 (the author could not run Docker). Only a plain build and run was checked; a cloud host was not tried.

## 3. Cloud (guide only, not deployed)

The same container can run on any host that runs containers and allows outbound connections. Steps in general:

1. Build and push the image to a registry the host can read.
2. Store the keys in the host's secret store, not in the image or the repository. Pass them as environment variables.
3. Run one container with the command `python src/main.py start`. No inbound port is needed for audio. The worker may serve a small health endpoint; check `python src/main.py start --help` for its port and use it for the host's health check.
4. Mount a persistent volume at `/app/logs` if you want to keep call logs, or ship them elsewhere. Logs hold names and free text a caller says, so protect and expire them (see below).
5. Use the host's log view and restarts for monitoring. Watch for `provider error`, `TTS provider failing` and `scope hit` lines.

LiveKit Cloud also offers agent hosting through its CLI. Check its current pricing and the quota on the free Build plan first. If it needs a paid plan, do not use it. We did not try it.

### What changes in production

- **Scale:** one worker handles several sessions, but the free tiers cap the real limit: LiveKit Build allows 5 concurrent sessions, Groq about 8000 tokens per minute and Sarvam a small credit. These are not production limits.
- **Secrets:** use the platform's secret store and rotate keys.
- **Privacy:** call logs keep names and free text. Add retention (automatic deletion) and access control before real callers use it.
- **Monitoring and uptime:** not built. A health check, alerts on provider errors and a dashboard over `analytics.json` are in the [roadmap](ROADMAP.md).
- **Telephony:** a real phone number needs a SIP trunk through LiveKit. Not set up here.
