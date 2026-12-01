"""On-demand packs shown in the studio's host controls."""
import json
from typing import Literal

from pydantic import BaseModel
from studio_setup import REQUIREMENTS, ENGINES, CHATTER_MODELS, APPLIO_PATHS, SOURCES, chatter_snapshot

class PreparePack(BaseModel):
    engine: Literal["chatterbox","turbo","kokoro","f5","fish","applio","design","dubbing","argos","enhance"]

PACKS = {
    "chatterbox": ("Chatterbox", "English voice cloning"),
    "turbo": ("Chatterbox Turbo", "Expressive English speech"),
    "kokoro": ("Kokoro", "Lightweight multilingual speech"),
    "f5": ("F5-TTS", "Transcript-guided voice cloning"),
    "fish": ("Fish Speech", "Multilingual speech and performance directions"),
    "applio": ("Applio RVC", "Voice conversion and training"),
    "design": ("Qwen3-TTS VoiceDesign", "Generate voices from descriptions"),
    "dubbing": ("Whisper and speaker detection", "Local transcription and speaker labels"),
    "argos": ("Argos Translate", "Local translation with language pairs downloaded on first use"),
    "enhance": ("Resemble Enhance", "Studio-quality restoration for generated speech"),
}

def installed(engine, manifests):
    runtime = ENGINES / ("chatterbox" if engine == "turbo" else engine)
    if not (runtime / ".venv/.formant-runtime").is_file():
        return False
    if engine in SOURCES:
        _, _, folder, _, sentinel = SOURCES[engine]
        if not (runtime / folder / sentinel).exists():
            return False
    if engine in CHATTER_MODELS:
        try:
            return bool(chatter_snapshot(engine, offline=True))
        except (RuntimeError, OSError):
            return False
    if engine == "argos":
        return True
    if engine == "dubbing":
        return (runtime / "models/base.pt").is_file()
    folders = {"kokoro":"assets","applio":"upstream","design":"model","fish":"weights","f5":"model","enhance":"model"}
    groups = [(engine, runtime / folders[engine])]
    if engine == "f5":
        groups.append(("vocos", runtime / "model/vocos"))
    if engine == "applio" and not (runtime / "models/RVC Base.pth").is_file():
        return False
    try:
        for name, directory in groups:
            for filename, (size, _) in manifests[name]["files"].items():
                path = directory / (APPLIO_PATHS[filename] if name == "applio" else filename)
                if path.stat().st_size != size:
                    return False
    except OSError:
        return False
    return True

def catalog():
    manifests = json.loads((REQUIREMENTS / "model-files.json").read_text(encoding="utf8"))
    return [{"engine":engine, "name":title, "description":detail, "installed":installed(engine, manifests)}
            for engine,(title,detail) in PACKS.items()]

