from __future__ import annotations

import os
import sys
from pathlib import Path

# Ensure `backend/` is always importable whether pytest runs from repo root or backend/
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

# TestClient sends Host: testserver
os.environ.setdefault("SCOREOS_ALLOWED_HOSTS", "127.0.0.1,localhost,::1,testserver")
