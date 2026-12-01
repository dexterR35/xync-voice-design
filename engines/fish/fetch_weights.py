"""Download or repair the studio's pinned S2 Pro model files."""
from pathlib import Path
import subprocess

if __name__ == "__main__":
    root = Path(__file__).resolve().parents[2]
    subprocess.run([root / ".venv/Scripts/python.exe", root / "studio_setup.py", "fish"], check=True)
