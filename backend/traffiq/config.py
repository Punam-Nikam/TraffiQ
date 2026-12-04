"""All configuration comes from environment variables (.env). No secrets in code."""
import os
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]          # D:\VehicleDetection
load_dotenv(ROOT / ".env")

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://traffiq:traffiq@localhost:5432/traffiq")
MODEL_PATH = ROOT / os.getenv("MODEL_PATH", "yolo11n.pt")
DEFAULT_SOURCE = os.getenv("DEFAULT_SOURCE", "rtsp://127.0.0.1:8554/traffic")
COUNT_LINE = tuple(float(v) for v in os.getenv("COUNT_LINE", "0.0,0.6,1.0,0.6").split(","))
IMGSZ = int(os.getenv("IMGSZ", "480"))
CONF = float(os.getenv("CONF", "0.35"))
MIN_FPS = float(os.getenv("MIN_FPS", "3"))
CONGESTION_MEDIUM = int(os.getenv("CONGESTION_MEDIUM", "6"))
CONGESTION_HIGH = int(os.getenv("CONGESTION_HIGH", "12"))
MEDIAMTX_HOST = os.getenv("MEDIAMTX_HOST", "127.0.0.1")
MEDIAMTX_PORT = int(os.getenv("MEDIAMTX_PORT", "8554"))
VIDEOS_DIR = ROOT / "videos"
CROPS_DIR = ROOT / "outputs" / "crops"
SCHEMA_FILE = ROOT / "database" / "schema.sql"
CROPS_DIR.mkdir(parents=True, exist_ok=True)
VIDEOS_DIR.mkdir(parents=True, exist_ok=True)
