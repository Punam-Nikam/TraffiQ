# Real-Time Vehicle Analytics Pipeline (TRAFFIQ)

Live video → AI detection, tracking and colour classification → PostgreSQL → live React dashboard.

## Overview
A video file or camera is published as an RTSP stream through MediaMTX. A Python engine reads the
stream, detects vehicles (car, motorcycle, bus, truck), tracks each one with a temporary ID, estimates
its colour from the vehicle crop, and counts it **once** when it crosses a virtual line (direction IN/OUT).
Every event is stored in PostgreSQL and shown on a React dashboard.

## Architecture
```
MP4 / camera ──FFmpeg──► MediaMTX (RTSP :8554)
                              │
                              ▼
   Engine thread: OpenCV read → YOLO detect → ByteTrack IDs → line crossing
                  → crop → HSV colour classifier → event
                              │ (async queue + writer thread)
                              ▼
                        PostgreSQL (vehicle_events)
                              ▲
   FastAPI: REST (/api/events, /api/stats), annotated MJPEG video (/api/video)
                              ▲
                      React dashboard (Vite)
```

## About DeepStream (honest status)
The case study specifies NVIDIA DeepStream, which requires an NVIDIA GPU. The development machine
(Intel Core i3, no NVIDIA GPU) cannot run it, so **DeepStream is not implemented or tested**. The same
pipeline was built stage-for-stage with OpenCV, YOLO and ByteTrack, and the engine is isolated so a
DeepStream worker producing the same events could replace it on supported hardware.

| Case-study stage | DeepStream element | This project |
|---|---|---|
| Ingest RTSP | uridecodebin + nvstreammux | OpenCV `VideoCapture(rtsp://...)` |
| Primary detector | nvinfer (YOLO / TrafficCamNet) | Ultralytics YOLO11n |
| Tracker | nvtracker (NvDCF / SORT) | ByteTrack |
| Secondary classifier (colour) | nvinfer on object crops | HSV classifier on vehicle crops (`colour.py`) |
| Line crossing | nvdsanalytics | cross-product side test (`engine.py`) |
| Insert from probe | pad probe + DB | queue + writer thread (`db.py`) |

## Prerequisites
Windows 10/11, Docker Desktop, Python 3.10+, Node.js 18+, FFmpeg, Git. About 10 GB free disk space.

## Installation and run (PowerShell, from the project folder)
1. **Infrastructure**
   ```powershell
   docker start vehicle-mediamtx      # or: docker run -d --name vehicle-mediamtx -p 8554:8554 -p 8888:8888 bluenviron/mediamtx:1
   docker compose -f docker-compose.db.yml up -d
   docker ps                          # traffiq-postgres (5433) and vehicle-mediamtx should be Up
   ```
2. **Add a sample traffic video** as `videos\traffic.mp4` (videos are not stored in Git).
3. **Backend**
   ```powershell
   python -m venv venv
   .\venv\Scripts\Activate.ps1
   Copy-Item .env.example .env
   python -m pip install -r backend\requirements.txt
   cd backend
   python -m uvicorn traffiq.main:app --port 8000
   ```
   Check http://localhost:8000/api/health → `"database": true`.
4. **Frontend** (new terminal)
   ```powershell
   cd frontend
   npm install --legacy-peer-deps
   npm run dev
   ```
   Open http://localhost:5173, choose a source and press Start.
5. **Optional live RTSP source** (new terminal)
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\scripts\publish_rtsp.ps1
   ```
   Verify in VLC: `rtsp://127.0.0.1:8554/traffic`.

## Configuration (`.env`)
| Variable | Meaning |
|---|---|
| `DATABASE_URL` | PostgreSQL connection (Docker container on port 5433) |
| `COUNT_LINE` | Counting line `x1,y1,x2,y2` as fractions of the frame (default `0,0.6,1,0.6`) |
| `IMGSZ`, `CONF` | YOLO input size and confidence threshold (smaller IMGSZ = faster on CPU) |
| `CONGESTION_MEDIUM/HIGH` | Vehicles-in-view thresholds for congestion level |
| `MIN_FPS` | Raises a low-FPS alert below this value |

## Database
`vehicle_events(id, session_id, vehicle_id, vehicle_type, colour, confidence, direction, line_name, crop_path, event_ts)`
with `UNIQUE(session_id, vehicle_id, line_name)` so one vehicle is counted once per line per session.
```powershell
docker exec -it traffiq-postgres psql -U traffiq -d traffiq -c "SELECT vehicle_id, vehicle_type, colour, direction, event_ts FROM vehicle_events ORDER BY id DESC LIMIT 10;"
```

## How the core logic works
1. **Detect**: YOLO finds cars, motorcycles, buses and trucks per frame.
2. **Track**: ByteTrack gives each vehicle a temporary ID that persists across frames.
3. **Count once**: the vehicle's bottom-centre point is tested against the line (sign of a cross product).
   A sign change means it crossed; its ID goes into a `counted` set, and the database unique key is a second guard.
4. **Colour**: the centre of the vehicle crop is converted to HSV and pixels vote for a colour name.
5. **Store**: events go into a queue; a writer thread inserts them so inference never waits on the database.
6. **Show**: FastAPI serves events, stats and an annotated MJPEG stream; React displays them.

## Known limitations
- Colour is an HSV estimate; night, glare and shadows reduce accuracy.
- Tracker IDs can switch after heavy occlusion, which may cause a rare double count.
- CPU-only inference is limited to a few frames per second.
- Not implemented: DeepStream, number plates, make/model, speed, helmet, red-light, wrong-way detection.

## Troubleshooting
- *Database password error*: another PostgreSQL may own port 5432. This project uses 5433.
- *`No module named psycopg2`*: the venv is not active. Run `.\venv\Scripts\Activate.ps1`.
- *Counts stay 0*: move `COUNT_LINE` so the yellow line sits where vehicles cross, then restart the backend.
- *Docker or npm "no space left"*: free disk space on C:, then `docker system prune -f`.

## Project structure
`backend/traffiq/` (config, db, engine, colour, main) · `database/schema.sql` · `frontend/` · `scripts/` · `docs/`