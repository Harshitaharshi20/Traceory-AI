# Security policy

Traceory v1 is an authenticated local interview/demo product. Do not expose it
to the public Internet or upload untrusted media without additional isolation.

Controls: PBKDF2 salted password hashes, HTTP-only expiring same-site session
cookies, request-intent header for mutations, no cross-origin HTTP API, same
origin and owner checks for live WebSockets, owner-constrained database reads,
bounded file/frame lengths and processing duration, format/protocol limits,
bounded worker concurrency and FFmpeg process cleanup.

Remaining production work: TLS, distributed abuse prevention, per-user
resource and storage quotas beyond registry/active-job limits, key rotation,
process sandboxing, monitoring, data retention, disaster recovery and a formal
security audit. Signing key and local database must never be committed.
Use only media you may lawfully process. A match is a registry association,
not proof of ownership or infringement.

Report issues privately to the maintainer if a private reporting channel is
available. Do not include private media, credentials or exploit details in
public issues.
