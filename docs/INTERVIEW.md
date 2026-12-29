# Interview demonstration and talking points

## Before the interview

Run the documented Windows or Linux setup; create a test account and complete
the flow with the included synthetic clip. Verify the live UI on your actual
browser, check the installation and record a short screen capture only if it
works. Run the integration suite yourself and know what every test asserts.
For the job resume, keep unverified claims as design goals.

## Suggested 5–7 minute demonstration

1. Explain the problem: distinct authorized media copies should carry distinct
   signed identifiers so detected copies can be mapped to a registry.
2. Show overview, protect the synthetic clip as "Partner A", and queue another
   copy as "Partner B". Show the two worker jobs, progress and completed results.
3. Download the protected video. Explain the moving DCT coefficient trajectory
   and why no overt overlay is needed. Verify its registered identifier.
4. Verify the original clip: no registered marker detected. Show private
   registry and processing events.
5. On Live studio, choose Protect live frames for a local video and explain
   one-frame backpressure. Select Verify live frames with a protected video to
   show live extracted signatures. Browser recording is optional and must be
   independently checked on your machine.
6. Open architecture diagram, tests, benchmark and limitations; explain the
   deployment boundary.

## Speak naturally

"I designed Traceory as a copy fingerprinting and verification system. The
original challenge submission was a prototype. The current implementation
processes real video frames with FFmpeg and NumPy. It embeds a signed copy
identifier in mid-frequency DCT coefficients and rotates the placement across
four quadrants. The backend has a persistent job ledger and an asynchronous
worker pool, so ingestion and verification jobs can run concurrently. The
verification pipeline extracts the signature and maps it to a user's private
copy registry."

Use wording that reflects your own understanding, contribution, and hands-on
results. Do not claim personal work you have not reviewed or performed.
The current revision was AI-assisted; reproduce and understand it before
including it as your interview evidence.

## Likely technical questions

**Why DCT rather than visible watermarking?**
Mid-frequency changes offer lower visibility than drawing an overt logo and
can survive some compression; unlike a logo, the signed payload can identify
a registry record. Robustness is limited and must be evaluated.

**Why HMAC?**
Authentication of the token helps reject random bit patterns and unauthorized
fabrication without the signing key. It does not cryptographically bind a
marker to the source pixels. The source SHA-256 records the ingested file, not
proof that the extracted token cannot be transferred.

**Why a worker queue?**
FFmpeg encoding and coefficient processing are expensive. The API accepts a
job quickly after streaming and storing the input; workers process it outside
the HTTP request. SQLite records job states and can restore interrupted jobs.
For multiple service instances use a distributed broker rather than an
in-process queue.

**How do concurrent jobs work?**
Worker coroutines take durable job IDs, perform blocking work via
asyncio.to_thread, and use atomic status updates. FFmpeg owns native decoding
and encoding subprocesses, while the database tracks transitions and progress.
The tests check overlapping worker execution and restart recovery.

**What about real-time detection?**
The live WebSocket pipeline processes frames as they arrive from an authorized
local source and returns a signed output or matching registry records. It does
not crawl other platforms or automatically establish copyright infringement.

**How is database isolation handled?**
A salted password hash and expiring session cookie authenticate each request.
Every sensitive record and video retrieval filters by owner ID. Cross-account
read, verification mapping and removal attempts are covered by tests.

**What are the limitations?**
Three synthetic benchmark clips are not a validated real-world dataset.
Imperceptibility is an objective; PSNR measures distortion but human testing
and robustness datasets remain necessary. A copied watermark is not evidence
of a particular person's intent. The current stack is single-instance and
local; deployment needs hardened isolation and distributed infrastructure.

## Resume wording after personally reproducing the work

- Implemented a dynamic transform-domain video watermarking and verification
  pipeline using Python, NumPy and FFmpeg, embedding signed copy identifiers
  into video frames and mapping detected signatures to a private registry.
- Built an authenticated FastAPI platform with a durable SQLite job ledger,
  concurrent async workers, live WebSocket frame processing, and owner-scoped
  media access.
- Tested video ingestion, verification, compression behavior, restart
  recovery, and account isolation on controlled synthetic media.

Avoid stating commercial-grade piracy detection, a guaranteed imperceptible
watermark, broad accuracy rates, or cross-platform surveillance without
independent evidence.
