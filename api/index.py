"""Vercel serverless entrypoint for UPI Sentinel (FastAPI/ASGI)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from webapp.app import app  # noqa: E402, F401  (Vercel expects `app`)
