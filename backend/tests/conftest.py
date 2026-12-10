import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["MM_OPENSEARCH_URL"] = ""          # LocalBackend
os.environ["MM_DATABASE_URL"] = "sqlite+aiosqlite:///:memory:"
os.environ["MM_FETCH_FULL_TEXT"] = "false"

FIX = Path(__file__).parent / "fixtures"
