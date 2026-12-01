"""Individually provisioned VCTK checkpoints trained and published by Nekochu."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CATALOG = json.loads((ROOT / "requirements/rvc-voices.json").read_text(encoding="utf8"))


def choices():
    for key, entry in CATALOG["voices"].items():
        person = entry["speaker"]
        yield {"id": key, "name": f"VCTK {person.upper()}", "gender": entry["gender"], "language": "English",
               "detail": f"{entry['gender']} · English · Trained RVC voice",
               "url": f"/rvc-samples/{person}.wav"}


def install(name):
    from studio_setup import progress, verified_download
    if name not in CATALOG["voices"]:
        return
    entry = CATALOG["voices"][name]
    target = ROOT / "engines/applio/models" / name
    # Model files must match the published digest on download and after a local change.
    from studio_setup import digest
    marker = ROOT / ".studio-tools/verified" / f"rvc-{entry['speaker']}.txt"
    if target.is_file() and target.stat().st_size == entry["size"]:
        stamp = f"{entry['sha256']} {target.stat().st_mtime_ns}"
        if marker.is_file() and marker.read_text() == stamp:
            return
        if digest(target) == entry["sha256"]:
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.write_text(stamp)
            return
    progress(f"Downloading {name} ({entry['size'] / 2**20:.0f} MiB)")
    url = f"https://huggingface.co/{CATALOG['repo']}/resolve/{CATALOG['revision']}/{entry['path']}"
    verified_download(url, target, entry["sha256"])
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(f"{entry['sha256']} {target.stat().st_mtime_ns}")
