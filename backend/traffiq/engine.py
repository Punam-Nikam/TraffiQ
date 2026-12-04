"""
Vision engine - CPU development path (OpenCV + YOLO + ByteTrack).

Pipeline per frame (maps 1:1 to the DeepStream elements, see docs/ARCHITECTURE.md):
  read frame -> YOLO detect (cars/bikes/buses/trucks) -> ByteTrack assigns temporary IDs
  -> line-crossing check -> crop vehicle -> colour classifier -> event -> PostgreSQL queue

Runs in its own thread so the API stays responsive.
"""
import logging
import threading
import time
import cv2
from . import config
from .colour import estimate_colour

log = logging.getLogger("traffiq.engine")
CLASS_NAMES = {2: "car", 3: "motorcycle", 5: "bus", 7: "truck"}      # COCO class ids
BOX_COLOURS = {"car": (80, 200, 80), "motorcycle": (0, 165, 255), "bus": (255, 120, 40), "truck": (60, 60, 255)}


class Engine:
    def __init__(self, on_event, on_finish):
        self.on_event, self.on_finish = on_event, on_finish
        self._thread = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._jpeg = None
        self._model = None
        self.state = self._blank()

    @staticmethod
    def _blank():
        return dict(running=False, state="idle", source=None, session_id=None, fps=0.0, latency_ms=0.0,
                    last_frame_ts=None, active_vehicles=0, congestion="LOW", in_count=0, out_count=0,
                    reconnects=0, error=None, alerts=[])

    # ---------- public API ----------
    def start(self, source, session_id):
        with self._lock:
            if self._thread and self._thread.is_alive():
                raise RuntimeError("A session is already running - stop it first")
            self._stop.clear()
            self._jpeg = None
            self.state = self._blank()
            self.state.update(running=True, state="starting", source=source, session_id=session_id)
            self._thread = threading.Thread(target=self._run, args=(source, session_id), daemon=True, name="engine")
            self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=15)

    def status(self):
        return dict(self.state)

    def latest_jpeg(self):
        return self._jpeg

    # ---------- internals ----------
    def _alert(self, severity, message):
        alerts = self.state["alerts"]
        if any(a["message"] == message for a in alerts[-5:]):
            return
        alerts.append({"ts": time.strftime("%H:%M:%S"), "severity": severity, "message": message})
        del alerts[:-20]

    def _model_get(self):
        if self._model is None:
            from ultralytics import YOLO
            log.info("Loading model %s", config.MODEL_PATH)
            self._model = YOLO(str(config.MODEL_PATH))
        return self._model

    @staticmethod
    def _open(source):
        cap = cv2.VideoCapture(source)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)     # keep latency low for live streams
        return cap

    def _run(self, source, session_id):
        is_stream = str(source).lower().startswith(("rtsp://", "http://", "https://"))
        counted, last_side = set(), {}          # counted = track IDs that already crossed (count once!)
        in_c = out_c = frames = 0
        fps, t_prev = 0.0, time.time()
        cap = None
        try:
            model = self._model_get()
            cap = self._open(source if is_stream else str(config.VIDEOS_DIR / source))
            fails = 0
            while not self._stop.is_set():
                ok, frame = cap.read()
                if not ok:
                    if not is_stream:
                        self.state["state"] = "finished"
                        break
                    fails += 1
                    self.state.update(state="reconnecting", reconnects=self.state["reconnects"] + 1)
                    self._alert("critical", "RTSP stream disconnected - reconnecting")
                    cap.release()
                    time.sleep(min(2 * fails, 10))
                    cap = self._open(source)
                    continue
                fails = 0
                t0 = time.time()
                if frame.shape[1] > 960:        # shrink for CPU speed
                    s = 960 / frame.shape[1]
                    frame = cv2.resize(frame, None, fx=s, fy=s)
                H, W = frame.shape[:2]
                lx1, ly1, lx2, ly2 = (int(config.COUNT_LINE[0] * W), int(config.COUNT_LINE[1] * H),
                                      int(config.COUNT_LINE[2] * W), int(config.COUNT_LINE[3] * H))

                # ---- PRIMARY DETECTOR + TRACKER (YOLO + ByteTrack) ----
                res = model.track(frame, persist=True, tracker="bytetrack.yaml", classes=list(CLASS_NAMES),
                                  conf=config.CONF, imgsz=config.IMGSZ, verbose=False)[0]
                active = 0
                if res.boxes is not None and res.boxes.id is not None:
                    xyxy = res.boxes.xyxy.cpu().numpy()
                    ids = res.boxes.id.int().cpu().tolist()
                    clss = res.boxes.cls.int().cpu().tolist()
                    confs = res.boxes.conf.cpu().tolist()
                    active = len(ids)
                    for (bx1, by1, bx2, by2), tid, c, cf in zip(xyxy, ids, clss, confs):
                        vtype = CLASS_NAMES[c]
                        px, py = (bx1 + bx2) / 2, by2         # bottom-centre = where the vehicle touches the road
                        # ---- LINE CROSSING: which side of the line is the point on? ----
                        side = (lx2 - lx1) * (py - ly1) - (ly2 - ly1) * (px - lx1)
                        prev = last_side.get(tid)
                        last_side[tid] = side
                        if prev is not None and prev * side < 0 and tid not in counted:
                            counted.add(tid)
                            direction = "IN" if side > 0 else "OUT"
                            in_c += direction == "IN"
                            out_c += direction == "OUT"
                            crop = frame[max(0, int(by1)):int(by2), max(0, int(bx1)):int(bx2)]
                            colour = estimate_colour(crop)               # ---- SECONDARY CLASSIFIER ----
                            fname = f"s{session_id}_v{tid}.jpg"
                            cv2.imwrite(str(config.CROPS_DIR / fname), crop)
                            self.on_event(dict(session_id=session_id, vehicle_id=int(tid), vehicle_type=vtype,
                                               colour=colour, confidence=round(float(cf), 3), direction=direction,
                                               line_name="line1", crop_path=fname))
                        # ---- draw ----
                        col = BOX_COLOURS[vtype]
                        cv2.rectangle(frame, (int(bx1), int(by1)), (int(bx2), int(by2)), col, 2)
                        cv2.putText(frame, f"#{tid} {vtype} {cf:.2f}", (int(bx1), max(14, int(by1) - 5)),
                                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, col, 1, cv2.LINE_AA)

                cv2.line(frame, (lx1, ly1), (lx2, ly2), (0, 255, 255), 2)
                cv2.putText(frame, f"IN {in_c}  OUT {out_c}", (10, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 255, 255), 2)
                ok2, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 70])
                if ok2:
                    self._jpeg = buf.tobytes()

                # ---- health / analytics ----
                frames += 1
                now = time.time()
                fps = 0.9 * fps + 0.1 * (1.0 / max(now - t_prev, 1e-6)) if frames > 1 else 0.0
                t_prev = now
                cong = "HIGH" if active >= config.CONGESTION_HIGH else "MEDIUM" if active >= config.CONGESTION_MEDIUM else "LOW"
                if cong == "HIGH":
                    self._alert("warning", f"Congestion HIGH ({active} vehicles in view)")
                if frames > 30 and fps < config.MIN_FPS:
                    self._alert("warning", f"Low processing FPS ({fps:.1f})")
                self.state.update(state="running", fps=round(fps, 1), latency_ms=round((now - t0) * 1000),
                                  last_frame_ts=time.strftime("%H:%M:%S"), active_vehicles=active, congestion=cong,
                                  in_count=in_c, out_count=out_c)
        except Exception as e:  # noqa
            log.exception("Engine crashed")
            self.state.update(state="error", error=str(e))
        finally:
            if cap is not None:
                cap.release()
            if self.state["state"] not in ("error", "finished"):
                self.state["state"] = "stopped"
            self.state["running"] = False
            self.on_finish(session_id)
