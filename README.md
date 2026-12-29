# Traceory AI — Video Integrity Studio

Traceory AI is an MIT-licensed full-stack video fingerprinting and verification
system developed from the Google Solution Challenge prototype. This v1
implementation replaces the simulated backend with real computer-vision
processing, an authenticated browser studio, durable asynchronous jobs and a
persistent signature registry.

**Use only authorized media.** A match identifies a registered signed copy, not
a person or legal infringement. The system is designed for local interview
demonstrations and controlled evaluation, not untrusted public production use.

## Features

- Account registration, sign-in, sign-out, salted PBKDF2 password hashes,
  expiring HTTP-only sessions and owner-scoped access.
- Protective copy creation: a unique cryptographically authenticated token
  embedded into mid-frequency DCT coefficients across a four-position temporal
  trajectory. File copies are normalized to 640×360 at 24 fps and encoded as
  MP4 with optional original audio.
- Actual video verification at four samples per second, redundant coefficient
  voting, authenticated signature extraction and registry mapping.
- Live studio: select a local video or an optional camera, send grayscale
  frames over authenticated WebSockets, protect or inspect frames in real time.
  Protection can record a browser-generated video-only recording where
  MediaRecorder is supported.
- SQLite WAL database, persisted user/copy/job/event records, per-user history
  and output files. Two asynchronous workers by default, bounded job queues,
  state transitions, progress, failed jobs and restart recovery.
- FFmpeg child-process lifecycle management, bounded frame-by-frame memory
  processing, timeouts and input limits.
- Responsive HTML/CSS/JavaScript dashboard with overview, protection,
  verification, live studio, registry, downloads, removal and job history.
- Local API documentation, automated integration tests, synthetic benchmark,
  Docker Compose configuration and GitHub Actions CI.

No Gemini or Firebase credentials are needed. NumPy DCT processing is
deterministic computer vision, not a trained AI detector. "Imperceptible" is a
design goal, not a validated perceptual claim. The original Flutter code remains
as a separately labeled legacy demo; the supported functional frontend is the
new same-origin web application.

## Quick start on Windows

Install Python 3.12 and FFmpeg from their official sources. Confirm both
`ffmpeg -version` and `ffprobe -version` work in PowerShell.

```powershell
cd backend
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:OPENBLAS_NUM_THREADS="1"
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000 --workers 1 --ws-max-size 262144
```

Open **http://127.0.0.1:8000**, create a local account, then follow the interview
demonstration in [docs/INTERVIEW.md](docs/INTERVIEW.md).

### Linux/macOS

```bash
cd backend
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
OPENBLAS_NUM_THREADS=1 .venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port 8000 --workers 1 --ws-max-size 262144
```

### Docker

From the repository root: `docker compose up --build`. This maps port 8000 only
to localhost and uses a named private data volume. The Docker configuration
has not yet been built in the development executor.

## Demonstration (no private or copyrighted media needed)

Use the bundled synthetic test clip `demo/traceory-demo-input.mp4`.
1. Sign in, select Protect media and label it "Partner A", then upload.
2. Wait for the job to succeed; note the copy ID and download MP4.
3. Select Verify copy, upload the protected MP4, and inspect the matching ID.
4. Verify the original synthetic input as a negative control.
5. Protect the same input under "Partner B" and confirm a distinct copy ID.
6. Queue two jobs at once and inspect the job states.
7. Open Live studio, choose Protect live frames and play the input; stop after
   several seconds and download the recording if MediaRecorder is available.
   Open Verify live frames and inspect an existing marked copy. Browser media
   recording and camera behavior require desktop verification.

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| TRACEORY_DATA | backend/data | Private database, key and video storage |
| TRACEORY_WORKERS | 2 | Number of async file workers, 1–4 |
| TRACEORY_SECURE_COOKIE | 0 | Set to 1 only for HTTPS deployments |
| OPENBLAS_NUM_THREADS | 1 (recommended) | Limit NumPy BLAS threads |

Use exactly one Uvicorn server process; the file job worker pool is internal.
Multiple server instances require a dedicated distributed job broker and
coordinated recovery, which are not included. Never commit DATA, the signing
key or credentials. Previous visible-marker v0.1 data is not migrated into this
new version; preserve old folders separately. The new database is
`traceory-v1.sqlite3` and key is `watermark-v1.key`.

## API

The local [API reference](http://127.0.0.1:8000/docs) and OpenAPI JSON at
`/openapi.json` are generated from the actual service. Login uses cookie
authentication. All state-changing HTTP requests require
`X-Traceory-Request: 1`.

| Method | Path | Purpose |
|---|---|---|
| GET | /health | Server and worker capacity |
| POST | /api/auth/register, /api/auth/login, /api/auth/logout | Account lifecycle |
| GET | /api/auth/me | Current authenticated account |
| POST | /api/jobs?kind=embed or verify&filename=...&label=... | Raw video body (application/octet-stream), returns queued job |
| GET | /api/jobs, /api/jobs/{id} | Job list and status |
| GET | /api/copies, /api/copies/{id}/video | Private signature registry and video retrieval |
| DELETE | /api/copies/{id} | Remove own completed copy and its local file |
| GET | /api/stats, /api/events | Real user-specific statistics and events |
| POST | /api/live | Create pending live protection copy |
| WS | /ws/live/{copy_id} | Send 230,400-byte grayscale frames; receive marked frames |
| POST | /api/live/verify | Create pending live verification job |
| WS | /ws/verify/{job_id} | Send grayscale frames; receive JSON match evidence |
| POST | /api/live/{copy_id}/cancel, /api/live/verify/{job_id}/cancel | Cancel an unstarted session |

Files: at most 50 MiB, 0.25–90 seconds, resolution up to 1920×1080. Live: at most
90 seconds, 640×360 grayscale, one frame in flight, bounded frame rate and
limited simultaneous sessions. Local studio defaults to video-only live recording.

## Tests and benchmark

From backend with dependencies and FFmpeg available:

```bash
python -m unittest discover -s tests -v
python tools/benchmark.py --output ../docs/benchmark-results.json
```

[Verification report](VERIFICATION.md) records what was actually tested.
[Benchmark results](docs/benchmark-results.json) show three synthetic clips,
measured processing throughput and pre-/post-encoding PSNR. No generalized
accuracy, perceptual invisibility or real-world piracy-detection rate is claimed.

## Security and limits

This is an authenticated local application, not a hardened public service.
Treat all signing keys and media as private; a signed watermark is not
content-bound proof of ownership and can be copied, removed or degraded.
No scraping, platform-wide monitoring, legal accusation, external identity
tracking or RTMP/HLS broadcasting integration is implemented. Before public
deployment, implement HTTPS, robust abuse controls, hardened sandbox workers,
storage and user quotas, backups, monitoring and distributed queue semantics;
perform security and watermark robustness review.

See [architecture](docs/ARCHITECTURE.md), [security policy](SECURITY.md) and
[contribution guide](CONTRIBUTING.md). Original license retained.

### Optional desktop browser automation

With the studio already running on your own machine:

```powershell
cd backend
.\.venv\Scripts\python.exe -m pip install playwright
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\python.exe tools/browser_smoke.py --headful
```

The script creates a disposable account in your **local** database and tests the
browser upload/download/verify flow. It is supplied for desktop verification
but has not been executed successfully in this executor. Delete or use a
temporary TRACEORY_DATA folder for demo data.
