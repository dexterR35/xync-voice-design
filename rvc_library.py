"""Enumerate actual voice slots for the studio's RVC converter."""
import json
from pathlib import Path
from rvc_catalog import choices

BASE = "RVC Base.pth"
PREVIEWS = Path(__file__).resolve().parent / "static/rvc-speakers"


def voices(models):
    result = []
    additional = list(choices())
    bundled_names = {item["id"] for item in additional}
    for name in sorted({BASE} | {p.name for p in models.glob("*.pth") if p.is_file() and p.name not in bundled_names}):
        stem = Path(name).stem
        speakers = [(0, stem)]
        if name == BASE:
            # In the pinned 40 kHz generator rows 0 and 1 are identical.
            speakers.extend((i, f"RVC Base · speaker {i:03d}") for i in range(2, 109))
        else:
            metadata = (models / name).with_suffix(".speakers.json")
            if metadata.exists():
                try:
                    rows = json.loads(metadata.read_text(encoding="utf8"))
                    speakers = [(r["sid"], str(r["name"])[:100]) for r in rows[:4096]
                                if type(r["sid"]) is int and 0 <= r["sid"] < 1_000_000] or speakers
                except (OSError, ValueError, TypeError, KeyError):
                    pass
        for sid, title in speakers:
            voice = {"id": name if sid == 0 else f"{name}#speaker-{sid}", "name": title,
                     "model": name, "sid": sid, "detail": f"RVC · {stem} · speaker {sid}"}
            if name == BASE:
                preview = PREVIEWS / f"{sid:03d}.wav"
                if preview.is_file():
                    voice["url"] = "/rvc-speakers/" + preview.name
                elif sid == 0:
                    voice["url"] = "/rvc-preview.wav"
            result.append(voice)
    return result[:1] + additional + result[1:]

