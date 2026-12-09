"""Compatibility launcher for the dashboard in ``src/app.py``."""
from pathlib import Path
import runpy
import sys

SOURCE_ROOT = Path(__file__).resolve().parent / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))
runpy.run_path(str(SOURCE_ROOT / "app.py"), run_name="__main__")
