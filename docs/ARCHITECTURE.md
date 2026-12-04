# TRAFFIQ Architecture

```
MP4 / camera ──FFmpeg──► MediaMTX (RTSP :8554, HLS :8888)
                              │ rtsp://127.0.0.1:8554/traffic
                              ▼
        Vision engine (thread):  OpenCV read → YOLO detect → ByteTrack IDs
              → line-crossing → crop → HSV colour classifier → event
                              │ (async queue)
                              ▼
                        PostgreSQL (vehicle_events)
                              ▲
        FastAPI: REST (/api/events, /api/stats) + WebSocket (/ws) + MJPEG (/api/video)
                              ▲
                     React dashboard (Vite)
```

## Mapping to the company's DeepStream design
| Case-study requirement | DeepStream element | This project (CPU path) |
|---|---|---|
| Ingest RTSP | `uridecodebin` + `nvstreammux` | `cv2.VideoCapture(rtsp://...)` |
| Primary detector | `nvinfer` (YOLO / TrafficCamNet) | Ultralytics YOLO11n |
| Tracker | `nvtracker` (NvDCF / SORT) | ByteTrack (`bytetrack.yaml`) |
| Secondary classifier (colour) | `nvinfer` secondary, on object crops | `colour.py` HSV classifier on crops |
| Line crossing | `nvdsanalytics` | cross-product side test in `engine.py` |
| DB insert from probe | pad probe + psycopg2 / ZeroMQ | `db.enqueue_event` + writer thread |

**Honest status:** DeepStream needs an NVIDIA GPU; the development laptop has none, so DeepStream is NOT
implemented or tested. The engine is isolated in `engine.py` behind `start/stop/status/latest_jpeg`, so a DeepStream
worker emitting the same event dict can replace it on supported hardware without touching the DB, API or UI.
