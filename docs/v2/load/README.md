# Local load test results (2026-12-10)

Tool: `tools/loadtest/paperline_load.py` (standard library only). Each simulated
student registers, starts together with the others (barrier → worst-case start
burst), navigates and autosaves all 20 MCQs with ~1 s think time (0.5–1.5 s),
sends a heartbeat at most every 15 s, polls the clock ~20 % of the time, then
submits. Raw JSON: `run-10.json`, `run-25.json`, `run-50.json`.

**Environment:** one Windows 11 laptop running Docker Desktop; the production
image (`DEBUG=0`, gunicorn with **2 sync workers**, WhiteNoise) on
`127.0.0.1:8010`, PostgreSQL 17 in the compose `db` container, client on the
same machine. For the 25/50 runs the registration throttle was raised for the
test only (`PAPERLINE_RATE_REGISTER=1000/hour` via a temporary compose
override); the default (20/hour per IP) is unchanged.

| Students | Wall time | Failed journeys | HTTP errors | Autosave p50 / p95 / p99 | Navigate p95 | Start p95 | Submit p95 | Heartbeat p95 |
|---|---|---|---|---|---|---|---|---|
| 10 | 25.8 s | 0 | 0 | 38 / 59 / 246 ms | 66 ms | 191 ms | 93 ms | 60 ms |
| 25 | 30.0 s | 0 | 0 | 38 / 138 / 313 ms | 176 ms | 617 ms | 194 ms | 116 ms |
| 50 | 38.2 s | 0 | 0 | 84 / 471 / 598 ms | 448 ms | 777 ms | 178 ms | 398 ms |

Registration (password hashing, ~2–4 s p95 at 50) and the initial attempt-state
load (p95 0.75 s at 50) are the slowest calls; they happen once per student.

**What this does and does not show.** The think time is compressed (a real
student spends minutes per question, so real request rates are far lower than
here). Latency grows roughly with concurrency because two sync workers
serialise requests; no errors, deadlocks or failed submissions occurred.
Container CPU/memory were sampled only after each run (app ~140 MiB, database
~90–100 MiB), not at peak. These figures describe this machine only and must
not be extrapolated to Render/Neon free tiers (smaller CPU and memory, network
latency, cold starts, Neon pooler).
