-- TRAFFIQ schema (PostgreSQL). Applied automatically at backend start.
CREATE TABLE IF NOT EXISTS processing_sessions (
    id          SERIAL PRIMARY KEY,
    source      TEXT NOT NULL,
    engine      TEXT NOT NULL DEFAULT 'opencv-yolo-bytetrack',
    started_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    ended_at    TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS vehicle_events (
    id            BIGSERIAL PRIMARY KEY,
    session_id    INT REFERENCES processing_sessions(id) ON DELETE CASCADE,
    vehicle_id    INT NOT NULL,            -- temporary tracker ID, NOT a real-world identity
    vehicle_type  TEXT NOT NULL,           -- car / motorcycle / bus / truck
    colour        TEXT NOT NULL,           -- estimated from vehicle crop
    confidence    REAL,
    direction     TEXT NOT NULL,           -- IN / OUT
    line_name     TEXT NOT NULL DEFAULT 'line1',
    crop_path     TEXT,
    event_ts      TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- DB-level guarantee: one vehicle counted once per line per session
    UNIQUE (session_id, vehicle_id, line_name)
);
CREATE INDEX IF NOT EXISTS idx_events_ts ON vehicle_events (event_ts DESC);
CREATE INDEX IF NOT EXISTS idx_events_colour ON vehicle_events (colour);
CREATE INDEX IF NOT EXISTS idx_events_type ON vehicle_events (vehicle_type);
