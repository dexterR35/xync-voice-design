"""Private voice auditions and reusable reference profiles."""
import json
import re
import shutil
import time

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

import recording_library as library
from voice_catalog import DESIGN_LANGUAGES, starter_voices


# Speech models that can perform with a saved reference recording.
PROFILE_ENGINES = ("chatterbox", "turbo", "kokoro", "f5", "fish")


class Destinations(BaseModel):
    engines: list[str] = Field(default_factory=lambda: list(PROFILE_ENGINES), min_length=1, max_length=len(PROFILE_ENGINES))

    def chosen(self):
        engines = [engine for engine in PROFILE_ENGINES if engine in self.engines]
        if len(engines) != len(set(self.engines)):
            raise HTTPException(422, "Choose models from the studio's speech engines.")
        return engines


class SaveProfile(Destinations):
    name: str = Field(min_length=1, max_length=70)
    transcript: str = Field(min_length=1, max_length=1000)


def profile_metadata(path):
    try:
        record = json.loads(path.with_suffix(".profile.json").read_text(encoding="utf8"))
        data = {key: record[key] for key in ("direction", "language", "transcript", "name", "created")}
    except (OSError, ValueError, KeyError, TypeError):
        return {}
    # Profiles saved before destinations existed stay available everywhere.
    engines = record.get("engines")
    data["engines"] = [e for e in engines if e in PROFILE_ENGINES] if isinstance(engines, list) else list(PROFILE_ENGINES)
    return data


def available_in(profile, engine):
    return not profile or engine in profile["engines"]


def design_router(audition_folder, voice_folder, commit):
    router = APIRouter(prefix="/api/design")

    def audition(req, key):
        if not re.fullmatch("[a-f0-9]{32}", key):
            raise HTTPException(404, "Audition missing.")
        path = audition_folder(req) / (key + ".wav")
        if not path.is_file() or not path.with_suffix(".json").is_file():
            raise HTTPException(404, "Audition missing from this browser.")
        return path

    @router.get("/starters")
    def starters():
        return {"voices": list(starter_voices()), "languages": DESIGN_LANGUAGES}

    def profile_path(req, key):
        if not re.fullmatch("[a-f0-9]{32}", key):
            raise HTTPException(404, "Voice profile missing.")
        path = voice_folder(req) / (key + ".wav")
        if not path.is_file() or not path.with_suffix(".profile.json").is_file():
            raise HTTPException(404, "Voice profile missing from this browser.")
        return path

    @router.get("/voices")
    def saved_voices(req: Request):
        folder = voice_folder(req)
        found = []
        for path in folder.glob("*.wav") if folder.is_dir() else ():
            if profile := profile_metadata(path):
                found.append({"id": path.stem, "url": "/api/voices/" + path.stem, "removable": True, **profile})
        return sorted(found, key=lambda item: item["created"], reverse=True)

    @router.put("/voices/{key}/engines")
    def set_destinations(req: Request, key: str, body: Destinations):
        engines = body.chosen()
        with commit:
            meta = profile_path(req, key).with_suffix(".profile.json")
            record = json.loads(meta.read_text(encoding="utf8"))
            record["engines"] = engines
            pending = meta.with_suffix(".tmp")
            pending.write_text(json.dumps(record), encoding="utf8")
            pending.replace(meta)
        return {"id": key, "engines": engines}

    @router.get("/auditions")
    def auditions(req: Request):
        return library.legacy_list(audition_folder(req).parent, req.state.local, "design")

    @router.get("/auditions/{key}/audio")
    def listen(req: Request, key: str):
        return FileResponse(audition(req, key), media_type="audio/wav")

    @router.delete("/auditions/{key}")
    def discard(req: Request, key: str):
        return library.discard(audition_folder(req).parent, req.state.local, key, "design")

    @router.post("/auditions/{key}/save")
    def save(req: Request, key: str, body: SaveProfile):
        name, transcript, engines = body.name.strip(), body.transcript.strip(), body.chosen()
        if not name or not transcript:
            raise HTTPException(400, "Enter a name and the words spoken in the audition.")
        with commit:
            source = audition(req, key)
            take = json.loads(source.with_suffix(".json").read_text(encoding="utf8"))
            if not 5 < take["duration"] <= 30:
                raise HTTPException(422, "Render a reference longer than 5 seconds and at most 30 seconds. Adjust the audition script or delivery.")
            folder = voice_folder(req)
            folder.mkdir(parents=True, exist_ok=True)
            target = folder / source.name
            if target.is_file():
                return {"id": key, **profile_metadata(target)}
            if sum(p.stat().st_size for p in folder.glob("*.wav")) + source.stat().st_size > 512 * 2**20:
                raise HTTPException(413, "The voice library is full. Remove an unused reference first.")
            data = {"name": name, "transcript": transcript, "direction": take["direction"],
                    "language": take["language"], "created": time.time(), "engines": engines}
            pending = target.with_suffix(".part")
            try:
                shutil.copyfile(source, pending)
                target.with_suffix(".profile.json").write_text(json.dumps(data), encoding="utf8")
                pending.replace(target)
            finally:
                pending.unlink(missing_ok=True)
                if not target.exists():
                    target.with_suffix(".profile.json").unlink(missing_ok=True)
            return {"id": key, **data}

    return router
