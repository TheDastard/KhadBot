-- 0011_worker_heartbeats.sql
-- One row per running worker process, upserted on each heartbeat (src/khadbot/jobs/health.py), so `main.py worker
-- --list` and the Grafana jobs dashboard see the workers on every machine. A worker deletes its row when it stops;
-- a dead worker's row goes stale and the row prune deletes it (KHADBOT_RETENTION_WORKERS_DAYS).

CREATE TABLE worker_heartbeats (
    id text PRIMARY KEY,  -- hostname:pid
    hostname text NOT NULL,
    pid integer NOT NULL,
    version text,  -- KHADBOT_VERSION, null when unset
    queues text[] NOT NULL,
    started_at timestamptz NOT NULL,
    last_seen_at timestamptz NOT NULL
);
