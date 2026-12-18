"""Run the same CLI from the original VS Code entry point."""
from pathlib import Path
import runpy
import sys

if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root))
    runpy.run_path(str(root / "pipeline.py"), run_name="__main__")
