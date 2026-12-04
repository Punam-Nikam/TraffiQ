"""PostgreSQL access. Events are written ASYNCHRONOUSLY via a queue + writer thread,
so slow DB writes never slow down video processing."""
import logging
import queue
import threading
import psycopg2
import psycopg2.extras
from . import config

log = logging.getLogger("traffiq.db")
_q: "queue.Queue[dict]" = queue.Queue(maxsize=10000)
_writer = None


def conn():
    return psycopg2.connect(config.DATABASE_URL, connect_timeout=5)


def init_schema():
    with conn() as c, c.cursor() as cur:
        cur.execute(config.SCHEMA_FILE.read_text(encoding="utf-8"))
    log.info("Database schema ready")


def ping() -> bool:
    try:
        with conn() as c, c.cursor() as cur:
            cur.execute("SELECT 1")
        return True
    except Exception as e:  # noqa
        log.warning("DB ping failed: %s", e)
        return False


def create_session(source: str) -> int:
    with conn() as c, c.cursor() as cur:
        cur.execute("INSERT INTO processing_sessions(source) VALUES (%s) RETURNING id", (source,))
        return cur.fetchone()[0]


def end_session(session_id: int):
    try:
        with conn() as c, c.cursor() as cur:
            cur.execute("UPDATE processing_sessions SET ended_at=now() WHERE id=%s", (session_id,))
    except Exception as e:  # noqa
        log.error("end_session failed: %s", e)


def enqueue_event(ev: dict):
    try:
        _q.put_nowait(ev)
    except queue.Full:
        log.error("Event queue full - dropping event")


def _writer_loop():
    while True:
        ev = _q.get()
        for attempt in range(3):
            try:
                with conn() as c, c.cursor() as cur:
                    cur.execute(
                        """INSERT INTO vehicle_events
                           (session_id, vehicle_id, vehicle_type, colour, confidence, direction, line_name, crop_path, event_ts)
                           VALUES (%(session_id)s,%(vehicle_id)s,%(vehicle_type)s,%(colour)s,%(confidence)s,
                                   %(direction)s,%(line_name)s,%(crop_path)s,now())
                           ON CONFLICT (session_id, vehicle_id, line_name) DO NOTHING""", ev)
                break
            except Exception as e:  # noqa
                log.error("Insert failed (try %d): %s", attempt + 1, e)


def start_writer():
    global _writer
    if _writer is None:
        _writer = threading.Thread(target=_writer_loop, daemon=True, name="db-writer")
        _writer.start()


def _rows(sql, params=()):
    with conn() as c, c.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def stats() -> dict:
    total = _rows("SELECT count(*) n FROM vehicle_events")[0]["n"]
    group = lambda col: {r["k"]: r["n"] for r in _rows(f"SELECT {col} k, count(*) n FROM vehicle_events GROUP BY {col} ORDER BY n DESC")}
    hourly = [{"hour": r["h"].isoformat(), "count": r["n"]} for r in _rows(
        "SELECT date_trunc('hour', event_ts) h, count(*) n FROM vehicle_events "
        "WHERE event_ts > now() - interval '24 hours' GROUP BY h ORDER BY h")]
    return {"total": total, "by_type": group("vehicle_type"), "by_colour": group("colour"),
            "by_direction": group("direction"), "hourly": hourly}


def events(limit=50, colour=None, vtype=None, direction=None):
    where, params = [], []
    for col, val in (("colour", colour), ("vehicle_type", vtype), ("direction", direction)):
        if val:
            where.append(f"{col}=%s"); params.append(val)
    sql = "SELECT id, session_id, vehicle_id, vehicle_type, colour, confidence, direction, line_name, crop_path, event_ts FROM vehicle_events"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY event_ts DESC, id DESC LIMIT %s"
    params.append(min(int(limit), 1000))
    out = _rows(sql, params)
    for r in out:
        r["event_ts"] = r["event_ts"].isoformat()
    return out
