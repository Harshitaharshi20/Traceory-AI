# Traceory AI v1 verification report — 28 December 2026

## Verified implementation

| Resume capability | Implementation | Evidence and limitation |
|---|---|---|
| Trajectory-based dynamic watermark | Keyed 8×8 DCT coefficient sign modulation, four rotating quadrants | Raw frame test verifies all four phases, wrong key rejected. Low-visibility design; perceptual imperceptibility is not established. |
| Live video frames | Authenticated browser-facing WebSocket protection and verification endpoints | Real WebSocket tests plus TCP smoke test pass. Browser camera/recording itself not verified in this executor. |
| Unique copy fingerprinting | Random 64-bit ID + 64-bit truncated HMAC over identifier | Two simultaneously queued copies have distinct IDs; file and live mapping tests pass. Not content-bound proof. |
| Ingestion, extraction, signature mapping | Raw HTTP job upload, FFmpeg frame streaming, DCT detection and scoped SQLite registry | Real positive and negative media tests plus compression test. No third-party platform monitoring. |
| Event-driven async worker pools | Durable SQLite job states/events with asyncio queue and worker coroutines using threads | Two jobs overlap; restart recovery passes; single server process only. |
| Linux and process-level handling | FFmpeg child processes, frame-by-frame streaming, bounded resources and timeout/reaping | Integration tests executed in Linux with actual FFmpeg. No production isolation audit. |
| Full-stack product | User accounts, protected routes, video and live UI, registry, history, API docs, Docker config | Backend/API verified; JS syntax checked. Real-browser visual and UI automation are blocked; Docker and Flutter builds not tested. |

## Automated integration tests: 6 passed

Command: `cd backend && OPENBLAS_NUM_THREADS=1 python -m unittest discover -s tests -v`

- Raw coefficient encoding in all four phase locations, incorrect signing key
  rejection and bounded synthetic distortion.
- Account creation, login/logout, password hash, request-intent header and
  unauthenticated access.
- Two overlapping file protection jobs, different IDs, stored video with audio,
  verification, unmarked negative check, H.264 CRF 23 re-encoding, statistics,
  registry isolation, cross-account access/removal rejection, owned removal.
- Invalid/empty/oversized input and failed job behavior.
- Interrupted file job restart recovery.
- Live protection and verification WebSocket frames, origin restrictions,
  signature mapping and verification of a locally encoded live frame recording.

An additional live Uvicorn HTTP + TCP WebSocket smoke test passed: account,
API docs, upload, queued processing, download, verification, live embed,
live verify, and persisted result. JavaScript syntax checks passed.

Runtime: Python 3.12; FFmpeg 7.1.6; FastAPI 0.141.1; NumPy 2.3.5;
Uvicorn 0.52.1; HTTPX 0.28.1; websockets 16.0. HTTPX TestClient deprecation
warning observed, no test failure.

## Synthetic benchmark

Three generated 3-second 640×360/24 fps clips, evaluated on this Linux executor.
See `docs/benchmark-results.json` for exact results.

| Clip | Processing fps | Luma PSNR before encoding | Decoded output PSNR | Direct matches | CRF 23 matches | CRF 28 matches |
|---|---:|---:|---:|---:|---:|---:|
| Motion | 56.55 | 47.88 dB | 47.28 dB | 11/12 | 5/12 | 0/12 direct; authenticated aggregate |
| Color bars | 77.75 | 48.53 dB | 50.46 dB | 12/12 | 10/12 | 2/12 |
| Complex motion | 46.59 | 47.77 dB | 31.21 dB | 12/12 | 6/12 | 2/12 |

All three unmarked inputs had zero authenticated matches in this benchmark.
Successful matches at higher compression are limited evidence; some frames
did not match. Throughput is from short synthetic file processing, not a
real-world service SLA or browser frame latency. PSNR is not a perceptual study.
No dataset accuracy rate was calculated. Benchmark reruns can vary by hardware,
random ID, codec, and media.

## Pending verification

- Real desktop browser UI, responsiveness, camera permission/recording and
  the browser-based live pipeline must be verified on your machine.
  Browser automation in this executor could not launch a local Chromium
  binary, and the separate cloud browser could not reach the loopback server.
- Fresh dependency installation and Docker build were unavailable within
  this environment; Dockerfile and compose config are provided.
- GitHub Actions has been configured, not executed on GitHub.
- Legacy Flutter project was preserved but not rebuilt; the new functional
  UI uses HTML/CSS/JavaScript.
- No public deployment, generalized perceptual/robustness evaluation, external
  streaming platform integration or security audit was performed.
- Public GitHub repo was not changed. Patch can be applied to a review branch.
