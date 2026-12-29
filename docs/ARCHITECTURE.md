# Traceory AI v1: Architecture and Engineering Decisions

```mermaid
flowchart TD
    UI[Same-origin web studio] -->|Session cookie and HTTP| API[FastAPI]
    UI <-->|Signed live frame WebSockets| LIVE[Live protection and verification]
    API -->|Authoritative job and owner records| DB[(SQLite WAL)]
    API -->|Durable job ID after commit| QUEUE[Asyncio queue]
    QUEUE --> W1[Async worker 1]
    QUEUE --> W2[Async worker 2]
    W1 --> CV[FFmpeg decoder / NumPy DCT / encoder]
    W2 --> CV
    CV --> STORE[(Private MP4 files)]
    W1 --> DB
    W2 --> DB
    LIVE --> CV2[NumPy per-frame codec]
    LIVE --> DB
    DB --> API
```

## Data model

```mermaid
erDiagram
    USERS ||--o{ SESSIONS : authenticates
    USERS ||--o{ COPIES : owns
    USERS ||--o{ JOBS : submits
    USERS ||--o{ EVENTS : receives
    JOBS ||--o{ EVENTS : produces
    USERS {
        text id PK
        text username UK
        text password
        text created
    }
    SESSIONS {
        text token_hash PK
        text owner_id FK
        int expires
    }
    COPIES {
        text id PK
        text owner_id FK
        text label
        text mode
        text source_sha256
        text metrics
        int has_video
        text status
    }
    JOBS {
        text id PK
        text owner_id FK
        text kind
        text mode
        text status
        int progress
        text result
        text error
    }
    EVENTS {
        int id PK
        text owner_id FK
        text job_id FK
        text event_type
        text message
    }
```

## Watermark pipeline

1. Probe approved input formats and reject long/high-resolution files. Decode
   frames at a canonical 640×360 YUV420p geometry and 24 fps, using FFmpeg.
2. Generate a random 64-bit copy ID. Authenticate magic bytes + ID with a
   truncated 64-bit HMAC-SHA256. The signed 144-bit payload does not embed
   names or personal identifiers.
3. Compute 8×8 orthonormal discrete cosine transforms on selected luminance
   blocks. A key-derived block permutation in each quadrant spreads the payload
   over five redundant locations per bit. Adjust two mid-frequency coefficient
   differences to encode signs, avoiding changes to DC directly.
4. Rotate among four spatial quadrants every 12 file frames (six frames in live
   studio) to create the temporal trajectory. Reconstruct and clip luminance,
   preserve chroma and encode output. This is a discrete trajectory, not a
   continuous Lissajous movement.
5. Verification decodes at 4 fps for file inputs, scans all quadrants, majority
   votes over repetitions and validates the HMAC. It may aggregate frames with
   a strong preamble only if direct matching is unavailable.
6. Query the signed ID within the authenticated owner's registry. Report
   matching frame evidence and labels, not an unsupported "accuracy" score.

Transform embedding is content-altering; PSNR measures difference, not whether
a person can perceive it. Compression can erase coefficients. Geometry-changing
attacks, cropping, collusion, transfer of a marker to unrelated media, and
generalized robustness have not been validated.

## Queue and process lifecycle

Each raw upload is bounded, hashed and staged in a private incoming file. A
transaction inserts the job and its event before its identifier is offered to
an in-memory asyncio queue. Two worker coroutines normally run blocking
computer-vision work in threads, while FFmpeg handles native subprocess work.
Workers atomically claim queued jobs, update progress, commit terminal results
and delete staged media. File jobs marked running after a crash are requeued
when the single server starts. Live jobs are explicitly terminal on restart.
This gives durable at-least-once processing on one server, not exactly-once
distributed behavior. FFmpeg is launched without shell invocation and limited
threads, with timeout watchdogs and process reaping.

The live data plane is separate: each authenticated WebSocket receives one
grayscale frame, performs codec work outside the event loop, returns the
marked frame or JSON evidence and applies backpressure. It expires after a
bounded session. Browser recording is separate from server MP4 storage.

## Storage and isolation

SQLite WAL is appropriate for this single-instance local workload and makes
setup reproducible. Owner-filtered queries and signed session auth isolate
copies, jobs and evidence. Media and signing key are in a private persistent
volume, not served from a public static directory. Copy removal deletes the
local output; earlier job history stays as historical evidence. No personal
identity is encoded in the watermark.

For a multi-instance production design: PostgreSQL for concurrent metadata
writes, durable broker (Redis Streams/RabbitMQ/Kafka according to throughput
requirements), object storage, isolated media worker containers, per-tenant
quotas, observability, strong rate limiting and key rotation/versioning.
These are design extensions, not implemented claims.
