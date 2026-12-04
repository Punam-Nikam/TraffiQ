"""TRAFFIQ API: REST + WebSocket + MJPEG video. Run: uvicorn traffiq.main:app --port 8000"""
import asyncio
import csv
import io
import logging
import socket
import time
from pathlib import Path
from fastapi import FastAPI, File, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from . import config, db
from .engine import Engine

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("traffiq.api")

app = FastAPI(title="TRAFFIQ")
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                   allow_methods=["*"], allow_headers=["*"])
app.mount("/crops", StaticFiles(directory=str(config.CROPS_DIR)), name="crops")
engine = Engine(on_event=db.enqueue_event, on_finish=db.end_session)


@app.on_event("startup")
def startup():
    try:
        db.init_schema()
    except Exception as e:  # noqa
        log.error("DB not ready: %s (is the traffiq-postgres container running?)", e)
    db.start_writer()


@app.on_event("shutdown")
def shutdown():
    engine.stop()


def _tcp_ok(host, port):
    try:
        with socket.create_connection((host, port), timeout=1):
            return True
    except OSError:
        return False


@app.get("/api/health")
def health():
    st = engine.status()
    return {"api": True, "database": db.ping(), "mediamtx": _tcp_ok(config.MEDIAMTX_HOST, config.MEDIAMTX_PORT),
            "ai_engine": st["state"], "model": config.MODEL_PATH.name, "engine_type": "opencv-yolo-bytetrack (CPU)",
            "fps": st["fps"], "latency_ms": st["latency_ms"], "last_frame": st["last_frame_ts"],
            "time": time.strftime("%H:%M:%S")}


class StartReq(BaseModel):
    source: str      # "traffic.mp4" (file in /videos) or an rtsp:// URL


@app.post("/api/session/start")
def start(req: StartReq):
    src = req.source.strip()
    if not src.lower().startswith(("rtsp://", "http://", "https://")):
        src = Path(src).name                              # block path traversal
        if not (config.VIDEOS_DIR / src).exists():
            raise HTTPException(404, f"Video '{src}' not found in /videos")
    try:
        sid = db.create_session(src)
        engine.start(src, sid)
    except RuntimeError as e:
        raise HTTPException(409, str(e))
    except Exception as e:  # noqa
        raise HTTPException(500, f"Could not start: {e}")
    return {"session_id": sid, "source": src}


@app.post("/api/session/stop")
def stop():
    engine.stop()
    return engine.status()


@app.get("/api/status")
def status():
    return engine.status()


@app.get("/api/videos")
def videos():
    exts = {".mp4", ".avi", ".mov", ".mkv"}
    return [p.name for p in sorted(config.VIDEOS_DIR.iterdir()) if p.suffix.lower() in exts]


@app.post("/api/videos/upload")
async def upload(file: UploadFile = File(...)):
    name = Path(file.filename or "").name
    if Path(name).suffix.lower() not in {".mp4", ".avi", ".mov", ".mkv"}:
        raise HTTPException(400, "Only mp4/avi/mov/mkv allowed")
    size = 0
    with open(config.VIDEOS_DIR / name, "wb") as f:
        while chunk := await file.read(1 << 20):
            size += len(chunk)
            if size > 500 * 1024 * 1024:
                raise HTTPException(413, "File over 500 MB")
            f.write(chunk)
    return {"saved": name}


@app.get("/api/stats")
def stats():
    return db.stats()


@app.get("/api/events")
def events(limit: int = 50, colour: str = None, vehicle_type: str = None, direction: str = None):
    return db.events(limit, colour, vehicle_type, direction)


@app.get("/api/events.csv")
def events_csv():
    rows = db.events(1000)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["id", "vehicle_id", "vehicle_type", "colour", "direction", "confidence", "timestamp"])
    for r in rows:
        w.writerow([r["id"], r["vehicle_id"], r["vehicle_type"], r["colour"], r["direction"], r["confidence"], r["event_ts"]])
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": "attachment; filename=traffiq_events.csv"})


@app.get("/api/video")
def video():
    """MJPEG stream of the annotated frames (boxes, IDs, counting line)."""
    def gen():
        while True:
            jpg = engine.latest_jpeg()
            if jpg:
                yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + jpg + b"\r\n"
            time.sleep(0.05)
    return StreamingResponse(gen(), media_type="multipart/x-mixed-replace; boundary=frame")


@app.websocket("/ws")
async def ws(sock: WebSocket):
    await sock.accept()
    try:
        while True:
            try:
                s = await asyncio.to_thread(db.stats)
            except Exception:  # noqa
                s = None
            await sock.send_json({"status": engine.status(), "stats": s})
            await asyncio.sleep(1)
    except (WebSocketDisconnect, RuntimeError):
        pass
