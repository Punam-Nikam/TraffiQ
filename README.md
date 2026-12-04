# Real-Time Vehicle Analytics Pipeline (TRAFFIQ)

Live video → AI detection, tracking and colour classification → PostgreSQL → live React dashboard.

# TraffiQ: Real-Time Vehicle Analytics Pipeline

**Live video in, traffic intelligence out.** TraffiQ ingests a live RTSP stream, detects and tracks vehicles, classifies their colour, counts each vehicle exactly once as it crosses a virtual line, stores every event in PostgreSQL, and shows it all on a live web dashboard.

`RTSP (MediaMTX)` → `YOLO detection` → `ByteTrack tracking` → `Colour classifier` → `Line-crossing count` → `PostgreSQL` → `FastAPI` → `React dashboard`

---

## Table of contents
1. [Features](#features)
2. [Architecture](#architecture)
3. [Important note about DeepStream](#important-note-about-deepstream)
4. [Tech stack](#tech-stack)
5. [Prerequisites](#prerequisites)
6. [Installation and run](#installation-and-run)
7. [Configuration](#configuration)
8. [How the core logic works](#how-the-core-logic-works)
9. [Database schema](#database-schema)
10. [API reference](#api-reference)
11. [Design decisions](#design-decisions)
12. [Known limitations](#known-limitations)
13. [Troubleshooting](#troubleshooting)
14. [Project structure](#project-structure)
15. [Future work](#future-work)

---

## Features

**Computer vision**
- Detects four vehicle classes: car, motorcycle, bus, truck.
- Tracks each vehicle across frames with a temporary ID (ByteTrack).
- Secondary classification stage: estimates vehicle colour from the cropped bounding box (HSV colour voting).
- Counts each vehicle **once** when it crosses a configurable virtual line, with direction (IN / OUT).

**Data and reliability**
- Every crossing is stored in PostgreSQL with vehicle ID, type, colour, direction, confidence, timestamp and a saved vehicle crop.
- Duplicate protection at two levels: in the engine (`counted` set) and in the database (`UNIQUE(session_id, vehicle_id, line_name)`).
- Asynchronous database writes through a queue and writer thread, so inference never waits on the database. Failed inserts are retried.
- Automatic reconnect when an RTSP stream drops, with alerts.

**Dashboard (React)**
- Start and stop a processing session from the browser.
- Live annotated video (bounding boxes, track IDs, counting line, IN/OUT counters).
- Live counters, congestion level, FPS and latency.
- Breakdowns by colour, vehicle type and direction.
- Alerts for stream disconnects, low processing FPS and high congestion.
- Searchable event table with filters, vehicle crop thumbnails and CSV export.

---

## Architecture

```mermaid
flowchart LR
    A[MP4 file or camera] -->|FFmpeg publish| B[MediaMTX<br/>RTSP :8554]
    B -->|RTSP| C[Engine thread<br/>OpenCV reader]
    C --> D[YOLO<br/>detect vehicles]
    D --> E[ByteTrack<br/>assign IDs]
    E --> F[Line-crossing<br/>logic]
    F --> G[Colour classifier<br/>on vehicle crop]
    G -->|event queue| H[(PostgreSQL)]
    H --> I[FastAPI<br/>REST + MJPEG]
    C -->|annotated frames| I
    I --> J[React dashboard]
```

**How a frame travels from MediaMTX to React**

1. FFmpeg publishes a looping traffic video to MediaMTX, so a file behaves like a CCTV camera at `rtsp://127.0.0.1:8554/traffic`.
2. The engine thread pulls the RTSP stream with OpenCV, one frame at a time.
3. YOLO detects vehicles. ByteTrack gives each a temporary ID.
4. The engine checks whether each tracked vehicle crossed the counting line. On a crossing it crops the vehicle and the colour classifier labels it.
5. The event goes into an in-memory queue. A separate writer thread inserts it into PostgreSQL.
6. FastAPI serves events and statistics as JSON, and the annotated frames as an MJPEG stream.
7. The React dashboard displays the live feed, counters, charts and the events table.

Browsers cannot play RTSP directly, so the dashboard shows the annotated MJPEG feed produced by the backend. MediaMTX also exposes HLS (port 8888) for a future browser-native player.

---

## Important note about DeepStream

The case study specifies the NVIDIA DeepStream SDK. DeepStream requires a supported NVIDIA GPU, and the development machine (Intel Core i3, integrated graphics, no NVIDIA GPU) cannot run it. **DeepStream is therefore not implemented or tested in this project, and it is not claimed to be.**

Instead, the same pipeline was built stage for stage with OpenCV, YOLO and ByteTrack on CPU. The AI engine is isolated in `backend/traffiq/engine.py` behind a small interface (`start`, `stop`, `status`, `latest_jpeg`, plus an event callback). A DeepStream worker that emits the same event records could replace it on supported hardware without changing the database, API or dashboard.

| Case-study stage | DeepStream element | This project (CPU) |
|---|---|---|
| Ingest RTSP | `uridecodebin` + `nvstreammux` | OpenCV `VideoCapture(rtsp://...)` |
| Primary vehicle detector | `nvinfer` (YOLO / TrafficCamNet) | Ultralytics YOLO11n |
| Multi-object tracker | `nvtracker` (NvDCF / SORT) | ByteTrack |
| Secondary classifier (colour) | secondary `nvinfer` on object crops | HSV classifier on vehicle crops (`colour.py`) |
| Line crossing | `nvdsanalytics` | cross-product side test (`engine.py`) |
| Async DB insert from probe | pad probe + DB connector / ZeroMQ | queue + writer thread (`db.py`) |

---

## Tech stack

| Layer | Technology |
|---|---|
| Video broker | MediaMTX (RTSP, HLS) in Docker |
| Stream publisher | FFmpeg |
| Vision | OpenCV, Ultralytics YOLO11n, ByteTrack |
| Database | PostgreSQL 16 in Docker |
| Backend | Python, FastAPI, Uvicorn, psycopg2 |
| Frontend | React 18, Vite |
| Version control | Git / GitHub |

---

## Prerequisites

- Windows 10/11 (commands below are PowerShell)
- Docker Desktop (running)
- Python 3.10 or newer
- Node.js 18 or newer
- FFmpeg (only for the live RTSP source)
- Git
- About 10 GB of free disk space (Docker images, `node_modules`, Python packages)

No GPU is required.

---

## Installation and run

Open PowerShell in the project folder.

### 1. Get the code
```powershell
git clone https://github.com/Punam-Nikam/TraffiQ.git
cd TraffiQ
```

### 2. Add a traffic video
Videos are not stored in Git. Put any traffic video at `videos\traffic.mp4`. A 720p clip with a clear road view works best.

### 3. Start MediaMTX and PostgreSQL
```powershell
docker run -d --name vehicle-mediamtx -p 8554:8554 -p 8888:8888 bluenviron/mediamtx:1
docker compose -f docker-compose.db.yml up -d
docker ps
```
If the `vehicle-mediamtx` container already exists, use `docker start vehicle-mediamtx` instead. `docker ps` should show `vehicle-mediamtx` and `traffiq-postgres` as `Up`. PostgreSQL is published on host port **5433** to avoid clashing with a local PostgreSQL on 5432.

### 4. Backend
```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
Copy-Item .env.example .env
python -m pip install -r backend\requirements.txt
cd backend
python -m uvicorn traffiq.main:app --port 8000
```
The log should say `Database schema ready`. Check http://localhost:8000/api/health, which should return `"database": true` and `"mediamtx": true`. Interactive API docs are at http://localhost:8000/docs.

If PowerShell blocks the activation script, run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned` first.

### 5. Frontend (new terminal)
```powershell
cd frontend
npm install --legacy-peer-deps
npm run dev
```
Open http://localhost:5173, choose a source, and press **Start**.

### 6. Optional: live RTSP source (new terminal)
```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\publish_rtsp.ps1
```
This publishes the video to `rtsp://127.0.0.1:8554/traffic` (viewable in VLC), then choose the RTSP source in the dashboard. The script finds `ffmpeg.exe` on PATH or inside the project's `ffmpeg\` folder.

### 7. Verify data in PostgreSQL
```powershell
docker exec -it traffiq-postgres psql -U traffiq -d traffiq -c "SELECT vehicle_id, vehicle_type, colour, direction, event_ts FROM vehicle_events ORDER BY id DESC LIMIT 10;"
```

---

## Configuration

All settings live in `.env` (copy from `.env.example`). Secrets are never hard-coded.

| Variable | Default | Meaning |
|---|---|---|
| `DATABASE_URL` | `postgresql://traffiq:traffiq@127.0.0.1:5433/traffiq` | PostgreSQL connection string |
| `MODEL_PATH` | `yolo11n.pt` | YOLO weights file (relative to project root) |
| `DEFAULT_SOURCE` | `rtsp://127.0.0.1:8554/traffic` | Default RTSP source |
| `COUNT_LINE` | `0.0,0.6,1.0,0.6` | Counting line `x1,y1,x2,y2` as fractions of frame width/height. The default is a horizontal line at 60% height. |
| `IMGSZ` | `480` | YOLO input size. Smaller is faster on CPU. |
| `CONF` | `0.35` | Detection confidence threshold |
| `MIN_FPS` | `3` | Raise a low-FPS alert below this value |
| `CONGESTION_MEDIUM` | `6` | Vehicles in view for MEDIUM congestion |
| `CONGESTION_HIGH` | `12` | Vehicles in view for HIGH congestion |
| `MEDIAMTX_HOST` / `MEDIAMTX_PORT` | `127.0.0.1` / `8554` | Used by the health check |

The backend reads `.env` at startup. Restart it after any change.

**Placing the counting line:** the yellow line on the live feed is the counting line. Move it with `COUNT_LINE` so it crosses the road where vehicles pass, for example `0.0,0.5,1.0,0.5` for a horizontal line at half height. For the default line, **IN** means crossing from above to below, **OUT** the opposite.

---

## How the core logic works

### 1. Detect and track
`model.track(frame, persist=True, tracker="bytetrack.yaml", classes=[2,3,5,7])` runs YOLO and ByteTrack together. Only the COCO classes car (2), motorcycle (3), bus (5) and truck (7) are kept. Each detection returns a box, class, confidence and a temporary tracking ID. The ID is a tracker label, not a number plate or real-world identity.

### 2. Count each vehicle once
A vehicle appears in hundreds of frames, so counting detections would be wrong. For each tracked vehicle the engine takes the bottom-centre of its box (where it meets the road) and computes which side of the counting line it is on:

```
side = (x2 - x1) * (py - y1) - (y2 - y1) * (px - x1)
```

The sign of `side` tells the side of the line. When the sign flips between two frames, the vehicle crossed. Positive to negative or the reverse gives the direction (IN / OUT). The track ID is then added to a `counted` set so it can never be counted again in that session. The database adds a second guard (`UNIQUE(session_id, vehicle_id, line_name)` with `ON CONFLICT DO NOTHING`).

### 3. Classify colour (secondary stage)
At the moment of crossing, the vehicle is cropped from the frame. The central region of the crop (to avoid road and background) is resized and converted to HSV. Each pixel votes for a label: very dark is black; bright with low saturation is white; low saturation in between is grey; otherwise the hue range gives red, orange, yellow, green, blue or purple. The most common label wins. This is an estimate and is labelled as such in the UI.

### 4. Store asynchronously
The engine puts the event on a queue and continues with the next frame. A dedicated writer thread inserts events into PostgreSQL, retrying up to three times on failure. Slow or briefly unavailable databases therefore do not stall video processing.

### 5. Health, alerts and analytics
The engine measures FPS and per-frame latency, counts vehicles in view, and derives a congestion level (LOW / MEDIUM / HIGH) from the configured thresholds. It raises alerts for stream disconnects (and reconnects automatically with backoff), low FPS and high congestion.

---

## Database schema

```sql
processing_sessions(id, source, engine, started_at, ended_at)

vehicle_events(
  id, session_id, vehicle_id, vehicle_type, colour, confidence,
  direction, line_name, crop_path, event_ts,
  UNIQUE (session_id, vehicle_id, line_name)
)
```

Each processing run creates a `processing_sessions` row. Every counted crossing is a `vehicle_events` row with the required fields: vehicle ID, colour, timestamp and direction, plus type, confidence, line and the saved crop. The schema is created automatically when the backend starts (`database/schema.sql`). Indexes exist on timestamp, colour and type for fast filtering.

---

## API reference

Base URL: `http://localhost:8000`

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/health` | API, database, MediaMTX and engine status, FPS, latency |
| POST | `/api/session/start` | Start processing. Body: `{"source": "traffic.mp4"}` or an `rtsp://` URL |
| POST | `/api/session/stop` | Stop the current session safely |
| GET | `/api/status` | Live engine status, counters, congestion, alerts |
| GET | `/api/videos` | List videos in the `videos` folder |
| POST | `/api/videos/upload` | Upload a video (mp4/avi/mov/mkv, max 500 MB) |
| GET | `/api/stats` | Totals by type, colour and direction, plus hourly counts |
| GET | `/api/events` | Recent events. Filters: `limit`, `colour`, `vehicle_type`, `direction` |
| GET | `/api/events.csv` | Export events as CSV |
| GET | `/api/video` | Annotated live video (MJPEG) |
| WS | `/ws` | Status and statistics pushed every second |
| GET | `/crops/<file>` | Saved vehicle crop images |

Only one session can run at a time. Starting a second returns HTTP 409.

---

## Design decisions

- **Engine isolated from the rest of the system.** This is what keeps a future DeepStream worker a drop-in replacement.
- **Count once, enforced twice.** A set in memory for speed, a unique constraint in the database for correctness.
- **Async writes.** Inference latency should depend on the model, not on the database.
- **Configuration through environment variables.** No credentials or camera URLs in code.
- **Honest labelling.** Colour is shown as an estimate, tracker IDs as temporary, and unimplemented features are listed rather than faked.
- **File and RTSP sources share one code path.** A file source ends cleanly when the video finishes; an RTSP source reconnects with backoff.
- **Path safety.** Source file names are reduced to a base name to block path traversal, and uploads are type- and size-checked.

---

## Known limitations

- Colour is an HSV-based estimate. Night, glare and shadows reduce accuracy.
- Tracker IDs can switch after heavy occlusion, which may cause a rare double count.
- Inference runs on CPU, so the frame rate is modest (shown live on the dashboard). Lowering `IMGSZ` raises it.
- A single counting line is configured through `.env`. There is no in-browser line editor yet.
- The dashboard shows an annotated MJPEG feed rather than a native RTSP or HLS player.
- Not implemented: NVIDIA DeepStream, number-plate recognition, make/model recognition, speed estimation, helmet, red-light and wrong-way detection.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| `password authentication failed for user "traffiq"` | Another PostgreSQL probably owns port 5432. This project uses **5433**. Check `DATABASE_URL` in `.env` and restart the backend. |
| `No module named psycopg2` | The virtual environment is not active. Run `.\venv\Scripts\Activate.ps1` and use `python -m pip ...`. |
| `/api/health` shows `"database": false` | Check `docker ps` for `traffiq-postgres`, then re-test with `docker exec -it traffiq-postgres psql -U traffiq -d traffiq -c "select 1;"`. |
| Counts stay at 0 | Move `COUNT_LINE` so the yellow line crosses where vehicles pass, then restart the backend. |
| `ffmpeg` is not recognized | Put `ffmpeg.exe` in the project's `ffmpeg\` folder or on PATH. The publish script searches both. |
| `npm install` ERESOLVE error | Use `npm install --legacy-peer-deps`. |
| Docker "read-only file system" or npm `ENOSPC` | The disk is full. Free space on C:, run `docker system prune -f`, restart Docker Desktop. |
| Very low FPS | Set `IMGSZ=320` in `.env`, restart the backend, and use a 720p source video. |
| Status stays `reconnecting` | The RTSP stream is unavailable. Check the publisher terminal, or use a video file source. |

---

## Project structure

```
TraffiQ/
├── backend/
│   ├── requirements.txt
│   └── traffiq/
│       ├── config.py      # environment-based configuration
│       ├── db.py          # PostgreSQL access, async writer queue, queries
│       ├── engine.py      # detect, track, count, colour, annotate, health
│       ├── colour.py      # HSV colour classifier (secondary stage)
│       └── main.py        # FastAPI app: REST, WebSocket, MJPEG
├── database/
│   └── schema.sql         # PostgreSQL schema
├── docs/
│   └── ARCHITECTURE.md    # architecture and DeepStream mapping
├── frontend/              # React + Vite dashboard
│   └── src/ (App.jsx, main.jsx, style.css)
├── scripts/
│   └── publish_rtsp.ps1   # FFmpeg: publish a video to MediaMTX as RTSP
├── docker-compose.db.yml  # PostgreSQL container
├── .env.example           # configuration template
├── yolo11n.pt             # YOLO11 nano weights
└── README.md
```

---

## Future work

- Port the engine to a real NVIDIA DeepStream pipeline (`nvinfer`, `nvtracker`, `nvdsanalytics`) on a GPU machine, emitting the same event records.
- HLS or WebRTC player in the dashboard using MediaMTX's browser-friendly outputs.
- In-browser editor for counting lines, lanes and zones.
- Multiple cameras and lane-wise counts.
- A trained colour classifier to replace the HSV heuristic.
- Hourly and daily trend comparisons and PDF reports.

---

## Author

**Punam Nikam**, final-year MCA student. Built as the *Real-Time Vehicle Analytics Pipeline* assignment.
