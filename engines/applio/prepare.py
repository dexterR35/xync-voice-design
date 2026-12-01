"""Fetch Applio's published resources and export its 40 kHz base speaker for audition."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

ENGINE = Path(__file__).resolve().parent
UPSTREAM = ENGINE / "upstream"
MODELS = ENGINE / "models"
if __name__ == "__main__" and "--export" not in sys.argv:
    # Keep the historic standalone entry point and the queued installer identical.
    studio = ENGINE.parents[1]
    subprocess.run([studio / ".venv/Scripts/python.exe", studio / "studio_setup.py", "applio"], check=True)
    sys.exit()

import torch

os.chdir(UPSTREAM)
sys.path.insert(0, str(UPSTREAM))
from rvc.train.process.extract_model import extract_model

config_path = UPSTREAM / "assets/config.json"
if not config_path.exists():
    config = json.loads((UPSTREAM / "assets/config_template.json").read_text())
    config["discord_presence"] = False
    config_path.write_text(json.dumps(config), encoding="utf-8")
MODELS.mkdir(exist_ok=True)
model_file = MODELS / "RVC Base.pth"
if not model_file.exists():
    checkpoint = torch.load("rvc/models/pretraineds/hifi-gan/f0G40k.pth", map_location="cpu", weights_only=True)
    settings = json.loads(Path("rvc/configs/40000.json").read_text(), object_hook=lambda values: SimpleNamespace(**values))
    with tempfile.TemporaryDirectory(dir=MODELS) as work:
        stage = Path(work)
        (stage / "model_info.json").write_text(json.dumps({"embedder_model": "contentvec", "speakers_id": 1}))
        staged_model = stage / model_file.name
        extract_model(checkpoint["model"], 40000, "RVC Base", str(staged_model), 0, 0, settings, "HiFi-GAN")
        if not staged_model.is_file() or not staged_model.stat().st_size:
            raise RuntimeError("Could not export the base voice.")
        staged_model.replace(model_file)

