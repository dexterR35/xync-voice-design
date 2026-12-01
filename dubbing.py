"""Private, restartable dubbing projects and their background processing."""
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import threading
import time
import uuid

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, ConfigDict, Field

import dubbing_media as media
from studio_compute import compute_slot
from recording_library import project_record
from studio_setup import ROOT, interpreter, setup_lock
from voice_catalog import KOKORO_GROUPS

PROJECTS = ROOT / "dubbing-projects"
LANGUAGE = re.compile(r"[a-z]{2,3}(?:-[A-Za-z]{2,4})?")
ID = r"^[A-Za-z0-9_-]{1,64}$"
MAX_BYTES = 256 * 1024**2
MAX_OWNER = 4 * 1024**3
operations = threading.BoundedSemaphore(10)
active_counts = {}
running = {}
count_lock = threading.Lock()
imports = threading.BoundedSemaphore(2)


class Voice(BaseModel):
    engine: str = Field(min_length=1, max_length=40)
    voice: str = Field(min_length=1, max_length=255)
    transcript: str = Field(default="", max_length=4000)


class Speaker(Voice):
    id: str = Field(pattern=ID)
    name: str = Field(min_length=1, max_length=80)
    overrides: dict[str, Voice] = Field(default_factory=dict, max_length=12)


class Segment(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    id: str = Field(pattern=ID)
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    speaker: str = Field(pattern=ID)
    text: str = Field(min_length=1, max_length=5000)
    translations: dict[str, str] = Field(default_factory=dict, max_length=12)


class Update(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    revision: int = Field(ge=1)
    name: str | None = Field(default=None, min_length=1, max_length=120)
    source_language: str | None = Field(default=None, max_length=10)
    targets: list[str] | None = Field(default=None, max_length=12)
    speakers: list[Speaker] | None = Field(default=None, min_length=1, max_length=8)
    segments: list[Segment] | None = Field(default=None, max_length=1000)
    tone: str | None = Field(default=None, max_length=160)
    translator: str | None = Field(default=None, pattern="^(qwen|argos)$")
    original_mix: float | None = Field(default=None, ge=0, le=.5)
    bed_mix: float | None = Field(default=None, ge=0, le=1)
    timing: str | None = Field(default=None, pattern="^(natural|fit)$")
    speaker_count: int | None = Field(default=None, ge=0, le=8)


def validate(p):
    codes = p["targets"]
    if len(codes) > 12 or len(codes) != len(set(codes)) or any(not LANGUAGE.fullmatch(t) or t == "auto" for t in codes):
        raise HTTPException(422, "Enter up to twelve distinct target language codes.")
    if p["source_language"] != "auto" and not LANGUAGE.fullmatch(p["source_language"]):
        raise HTTPException(422, "Use auto or a source language code.")
    speakers = {s["id"] for s in p["speakers"]}
    if len(speakers) != len(p["speakers"]) or any(set(s.get("overrides", {})) - set(codes) for s in p["speakers"]):
        raise HTTPException(422, "Check speaker IDs and language-specific voice assignments.")
    seen = set()
    for seg in p["segments"]:
        if (seg["id"] in seen or seg["speaker"] not in speakers or not seg["text"].strip() or
                not .02 <= seg["end"] - seg["start"] or seg["end"] > p["duration"] + .001):
            raise HTTPException(422, "Every line needs a unique ID, text, a speaker and valid source times.")
        if set(seg["translations"]) - set(codes) or any(len(t) > 5000 for t in seg["translations"].values()):
            raise HTTPException(422, "Check the target language and length of each translation.")
        seen.add(seg["id"])


def folder(req, key):
    if not re.fullmatch(r"[a-f0-9]{32}", key):
        raise HTTPException(404, "Dubbing project not found.")
    return PROJECTS / req.state.owner / key


def read(path):
    try:
        project = json.loads((path / "project.json").read_text(encoding="utf8"))
        project.setdefault("translator", "qwen")
        return project
    except FileNotFoundError:
        raise HTTPException(404, "Dubbing project not found.")


def write(path, p):
    temp = path / (uuid.uuid4().hex + ".pending")
    try:
        temp.write_text(json.dumps(p, ensure_ascii=False), encoding="utf8")
        temp.replace(path / "project.json")
    finally:
        temp.unlink(missing_ok=True)


def locked(path):
    return setup_lock("dub-project-" + path.name)


def lease(path):
    """An OS lock survives browser reloads and is released if the worker process exits."""
    import msvcrt
    file = (path / ".active").open("a+b")
    file.seek(0)
    try:
        msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        return file
    except PermissionError:
        file.close()
        return None


def recover(path):
    p = read(path)
    if p["status"] == "running":
        handle = lease(path)
        if handle:
            handle.close()
            p.update(status="failed", phase="Interrupted", error="The host stopped. Run the step again to resume.",
                     revision=p["revision"]+1, updated=time.time())
            write(path, p)
    return p


def view(p, path):
    url = "/api/dubbing/projects/" + p["id"]
    visible = {k: v for k, v in p.items() if k not in {"outputs", "source", "video_codec", "bed_file"}}
    visible.update(source_url=url + "/source", preview_url=url + "/preview.wav",
                   transcript_url=url + "/transcript.srt", bed_url=url+"/bed" if p.get("has_bed") else None,
                   exports={lang: {kind: f"{url}/exports/{lang}/{kind}" for kind in
                            (("audio", "video", "srt") if p["has_video"] else ("audio", "srt"))}
                            for lang in p["outputs"]})
    for lang, run in p["outputs"].items():
        audio = path / "exports" / run / "audio.wav"
        if audio.is_file():
            key = project_record(path,"dub",audio,{
                "title":p["name"], "target":lang, "speakers":p["speakers"], "segments":p["segments"],
                "text":"\n".join(s["translations"].get(lang,s["text"]) for s in p["segments"]),
                "duration":p["duration"], "original_mix":p.get("original_mix",0), "tone":p.get("tone",""), "timing":p.get("timing","natural")})
            if key:
                visible["exports"][lang]["id"] = key
            else:
                del visible["exports"][lang]
    if p["status"] == "running":
        try:
            visible["phase"] = (path / ".progress").read_text(encoding="utf8")[:180] or p["phase"]
        except (OSError, UnicodeError):
            pass
    return visible


def free_space(path, required=0, *, kind="dubbing", limit=MAX_OWNER):
    if shutil.disk_usage(path).free < required + 512 * 1024**2:
        raise HTTPException(507, "The studio host needs at least 512 MiB of free space.")
    size = 0
    for file in path.rglob("*"):
        try:
            if file.is_file():
                size += file.stat().st_size
        except FileNotFoundError:
            pass
    if size + required >= limit:
        raise HTTPException(413, f"Private {kind} storage is full. Remove a project before continuing.")


def reserve(owner):
    with count_lock:
        if active_counts.get(owner, 0) >= 2:
            raise HTTPException(429, "Finish one of your two running dubbing operations before starting another.")
        if not operations.acquire(False):
            raise HTTPException(429, "The studio is processing ten dubbing jobs. Retry shortly.")
        active_counts[owner] = active_counts.get(owner, 0) + 1


def release(owner):
    with count_lock:
        active_counts[owner] -= 1
        if not active_counts[owner]:
            del active_counts[owner]
        operations.release()


def shutdown_dubbing():
    with count_lock:
        workers = list(running.items())
        for _, op in workers:
            op.cancel.touch()
    for thread, _ in workers:
        thread.join()


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def target_voice(language, index, gpu=0):
    family = language.split("-")[0]
    prefix = {"en":"b" if language.lower()=="en-gb" else "a", "es":"e", "fr":"f", "hi":"h", "it":"i",
              "ja":"j", "pt":"p", "zh":"z", "cmn":"z"}.get(family)
    choices = KOKORO_GROUPS[prefix][2].split() if prefix else []
    if family == "en" and prefix != "b":
        choices = ["af_heart", "am_michael", "bf_emma", "bm_george", "af_alloy", "am_onyx", "bf_lily", "bm_fable"]
    if (not gpu or (gpu < 2 and family != "en")) and choices:
        return {"engine":"kokoro", "voice":choices[index % len(choices)]}
    # Prefer distinct same-language reference voices; use another real local reference
    # if a language's native library is smaller than the number of speakers.
    fallbacks = ["af_heart", "am_michael", "bf_emma", "bm_george", "af_alloy", "am_onyx", "bf_lily", "bm_fable"]
    refs = [v for v in dict.fromkeys([*choices, *fallbacks]) if (ROOT/"static/previews"/(v+".wav")).is_file()]
    engine = "turbo" if gpu and family == "en" else "fish"
    if engine == "turbo":
        import soundfile as sf
        usable = [v for v in refs if sf.info(ROOT/"static/previews"/(v+".wav")).duration > 5]
        if usable:
            refs = usable
        elif refs:
            engine = "chatterbox"
    return {"engine":engine, "voice":"library-"+refs[index%len(refs)] if refs else "default"}


def new_speaker(index, targets, gpu):
    default = target_voice("en", index, gpu)
    return dict(id=f"sp{index+1}", name=f"Speaker {index+1}", **default, transcript="",
                overrides={lang:target_voice(lang,index,gpu) for lang in targets if lang != "en"})


def source_code(project):
    if project["source_language"] == "auto":
        return project.get("detected_language") or "auto"
    return project["source_language"]


def track_signature(project, target):
    cast = {s["id"]: s for s in project["speakers"]}
    lines = []
    for seg in project["segments"]:
        speaker = cast.get(seg["speaker"], {})
        voice = speaker.get("overrides", {}).get(target, speaker)
        text = seg["translations"].get(target)
        if not text and target == source_code(project):
            text = seg["text"]
        lines.append((seg["start"], seg["end"], text, voice.get("engine"), voice.get("voice"), voice.get("transcript", "")))
    mix = project.get("bed_mix", 1) if project.get("has_bed") else project["original_mix"]
    return fingerprint([project["timing"], mix, lines])


class Interrupted(Exception):
    pass


class Operation:
    def __init__(self, path):
        self.path = path
        self.progress = path / ".progress"
        self.cancel = path / ".cancel"

    def check(self):
        if self.cancel.exists():
            raise Interrupted()

    def stage(self, text):
        self.check()
        self.progress.write_text(text, encoding="utf8")


def transcribe(op, p, temp):
    op.stage("Waiting for the studio compute slot")
    with compute_slot(op.check):
        op.stage("Preparing the Whisper runtime and model")
        media.execute([sys.executable, ROOT / "studio_setup.py", "dubbing"], op.check, timeout=7200)
        spec = dict(language=p["source_language"].split("-")[0], speakers=p.get("speaker_count", len(p["speakers"])),
                    audio=str(op.path/"preview.wav"), result=str(temp/"result.json"), progress=str(op.progress))
        (temp/"spec.json").write_text(json.dumps(spec), encoding="utf8")
        media.execute([interpreter(ROOT/"engines/dubbing"), ROOT/"dubbing_transcribe.py", temp/"spec.json"],
                      op.check, timeout=7200)
    result = json.loads((temp/"result.json").read_text(encoding="utf8"))
    if not result["segments"]:
        raise ValueError("Whisper found no speech in this recording.")
    if len(result["segments"]) > 1000:
        raise ValueError("Split the recording into shorter projects to edit more than 1,000 lines.")
    needed = max(int(s["speaker"][2:]) for s in result["segments"])
    needed = max(needed, p.get("speaker_count", 0))
    cast = p["speakers"][:needed]
    for index in range(len(cast), needed):
        speaker = new_speaker(index, p["targets"], p.get("gpu_cast", False))
        if speaker["id"] in {s["id"] for s in cast}:
            speaker["id"] = "sp-" + uuid.uuid4().hex[:12]
        cast.append(speaker)
    for seg in result["segments"]:
        # Cluster labels follow speaker order, even after a user renames or reorders the cast.
        seg["speaker"] = cast[int(seg["speaker"][2:])-1]["id"]
    op.check()
    p.update(result, outputs={}, speakers=cast)


def translate(op, p, temp, target, overwrite):
    cache = op.path / "translations"
    cache.mkdir(exist_ok=True)
    source = source_code(p)
    translator = p.get("translator", "qwen")
    same = source.lower() == target.lower()
    rows = []
    requested = []
    for seg in p["segments"]:
        if not overwrite and seg["translations"].get(target, "").strip():
            continue
        key = fingerprint([translator, source, target, p["tone"] if translator == "qwen" else "", seg["speaker"], seg["text"]])
        file = cache / (key + ".txt")
        requested.append((seg, file))
        if same:
            file.write_text(seg["text"], encoding="utf8")
        elif not file.is_file() or overwrite:
            rows.append(dict(text=seg["text"], speaker=seg["speaker"], seconds=round(seg["end"]-seg["start"], 2),
                             output=str(file)))
    if rows:
        error = temp/"translation-error.txt"
        error.unlink(missing_ok=True)
        spec = dict(rows=rows, source=source, target=target, tone=p["tone"], progress=str(op.progress), error=str(error))
        (temp/"spec.json").write_text(json.dumps(spec), encoding="utf8")
        op.stage("Waiting for the local translator")
        with compute_slot(op.check):
            if translator == "argos":
                op.stage("Preparing Argos Translate")
                media.execute([sys.executable, ROOT/"studio_setup.py", "argos"], op.check, timeout=7200)
                runner = [interpreter(ROOT/"engines/argos"), ROOT/"dubbing_argos.py"]
            else:
                op.stage("Preparing Qwen")
                runner = [sys.executable, ROOT/"dubbing_translate.py"]
            try:
                media.execute([*runner, temp/"spec.json"], op.check, timeout=7200)
            except RuntimeError:
                if error.exists():
                    raise ValueError(error.read_text(encoding="utf8")[:360]) from None
                raise
    op.check()
    for seg, file in requested:
        seg["translations"][target] = file.read_text(encoding="utf8")
    if requested:
        p["outputs"].pop(target, None)


def render_track(op, p, temp, target, req, submit, settings, cancel_job):
    cache = op.path / "clips"
    cache.mkdir(exist_ok=True)
    speakers = {s["id"]: s for s in p["speakers"]}
    lines = []
    for seg in p["segments"]:
        text = seg["translations"].get(target, "").strip()
        if not text and target == source_code(p):
            text = seg["text"]
            seg["translations"][target] = text
        if not text:
            raise ValueError("Translate or enter the target text for every line before rendering.")
        speaker = speakers[seg["speaker"]]
        choice = speaker.get("overrides", {}).get(target, speaker)
        if choice["engine"] in {"applio", "design"}:
            raise ValueError("Choose a text-to-speech engine for this speaker.")
        fields = dict(engine=choice["engine"], voice=choice["voice"], text=text, device="auto",
                      transcript=choice.get("transcript", ""))
        language = target.lower().split("-")[0]
        if choice["engine"] == "kokoro":
            fields["speech_language"] = {"zh":"cmn", "en":"en-gb" if target.lower() == "en-gb" else "en-us",
                                         "pt":"pt-br", "fr":"fr-fr"}.get(language, language)
        elif choice["engine"] in {"chatterbox", "turbo"}:
            fields["speech_language"] = "zh" if language == "cmn" else language
        lines.append(fields)
    takes = []
    for index, fields in enumerate(lines):
        op.check()
        file = cache / (fingerprint([target, fields]) + ".wav")
        if not file.is_file():
            free_space(op.path.parent)
            op.stage(f"Queuing line {index+1} of {len(lines)}")
            job = submit(req, settings(**fields), directory=temp)
            try:
                while not job.done.wait(.5):
                    op.stage(f"Line {index+1}/{len(lines)} · {job.current_phase()}")
                op.check()
            except Interrupted:
                cancel_job(job)
                job.done.wait()
                raise
            if not job.take:
                raise ValueError(str(job.error or "The speech render was cancelled."))
            (job.directory / (job.id + ".wav")).replace(file)
        takes.append(file)
    op.stage("Fitting speech to the timeline and exporting")
    free_space(op.path.parent, round(p["duration"] * media.RATE * 12) +
               ((op.path/p["source"]).stat().st_size if p["has_video"] else 0))
    output = temp / "output"
    media.assemble(p, target, op.path/p["source"], takes, output, op.check)
    op.check()
    run = uuid.uuid4().hex
    exports = op.path/"exports"
    exports.mkdir(exist_ok=True)
    output.replace(exports/run)
    p["outputs"][target] = run
    view(p, op.path)


def dubbing_router(submit, settings, cancel_job, gpu_info=None):
    router = APIRouter(prefix="/api/dubbing/projects")

    @router.get("")
    def projects(req: Request):
        result = []
        for path in (PROJECTS / req.state.owner).glob("*"):
            if not (path/"project.json").is_file():
                continue
            with locked(path):
                try:
                    p = recover(path)
                except HTTPException:
                    continue
                result.append({k: p[k] for k in ("id","name","duration","has_video","targets","status","phase","updated")})
        return sorted(result, key=lambda p: p["updated"], reverse=True)

    @router.post("", status_code=201)
    def create(req: Request, file: UploadFile = File(...), name: str = Form(""), source_language: str = Form("auto"),
               targets: str = Form("en"), speakers: str = Form("auto", pattern="^(auto|[0-8])$"), tone: str = Form("", max_length=160),
               original_mix: float = Form(0, ge=0, le=.5), timing: str = Form("natural", pattern="^(natural|fit)$"),
               translator: str = Form("qwen", pattern="^(qwen|argos)$")):
        ext = Path(file.filename or "").suffix.lower()
        if ext not in media.MIME:
            raise HTTPException(422, "Choose a supported audio or video file.")
        size = file.file.seek(0, 2)
        if not 0 < size <= MAX_BYTES:
            raise HTTPException(413, "Choose a file under 256 MiB.")
        file.file.seek(0)
        key = uuid.uuid4().hex
        path = folder(req, key)
        if not imports.acquire(False):
            raise HTTPException(429, "Two media imports are already running.")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with setup_lock("dub-import-" + req.state.owner):
                free_space(path.parent, size)
                if sum(1 for d in path.parent.iterdir() if d.is_dir()) >= 40:
                    raise HTTPException(429, "Remove a project before importing another.")
                path.mkdir()
                source = path/("source" + ext)
                with source.open("wb") as dest:
                    shutil.copyfileobj(file.file, dest, length=1024*1024)
            duration, codec = media.import_media(source, path/"preview.wav")
            selected = [x.strip() for x in targets.split(",") if x.strip()]
            device = gpu_info() if gpu_info else {}
            available = device.get("total",0)-device.get("used",0) if device.get("cuda") else 0
            gpu = 2 if device.get("total",0)>=12 and available>=8 else int(available>=2)
            count = 0 if speakers == "auto" else int(speakers)
            cast = [new_speaker(i, selected, gpu) for i in range(max(1,count))]
            p = dict(id=key, name=(name.strip() or Path(file.filename).stem)[:120], source=source.name,
                     source_language=source_language, detected_language=None, targets=selected, speakers=cast, translator=translator,
                     segments=[], duration=duration, has_video=bool(codec), video_codec=codec, tone=tone, gpu_cast=gpu, speaker_count=count,
                     original_mix=original_mix, bed_mix=1.0, has_bed=False, bed_name="", timing=timing, status="idle", phase="Imported", error=None,
                     revision=1, updated=time.time(), outputs={})
            validate(p)
            write(path, p)
            return view(p, path)
        except (RuntimeError, ValueError) as exc:
            raise HTTPException(422, str(exc)) from exc
        finally:
            if path.exists() and not (path/"project.json").is_file():
                shutil.rmtree(path, ignore_errors=True)
            imports.release()

    @router.get("/{key}")
    def project(key: str, req: Request):
        path = folder(req, key)
        with locked(path):
            return view(recover(path), path)

    @router.put("/{key}")
    def update(key: str, req: Request, edit: Update):
        path = folder(req, key)
        with locked(path):
            p = recover(path)
            if p["status"] == "running" or p["revision"] != edit.revision:
                raise HTTPException(409, "This project changed or is processing. Reload before saving.")
            changes = edit.model_dump(exclude_none=True, exclude={"revision"})
            old_outputs = list(p["outputs"].values())
            signatures = {target: track_signature(p, target) for target in p["outputs"]}
            old_targets = set(p["targets"])
            old_segments = {s["id"]: s for s in p["segments"]}
            p.update(changes)
            for index, speaker in enumerate(p["speakers"]):
                if "targets" in changes:
                    speaker["overrides"] = {k:v for k,v in speaker.get("overrides", {}).items() if k in p["targets"]}
                    for lang in set(p["targets"]) - old_targets:
                        if lang.split("-")[0] != "en":
                            speaker["overrides"].setdefault(lang, target_voice(lang, index, p.get("gpu_cast", False)))
            for row in p["segments"]:
                if "targets" in changes:
                    row["translations"] = {k:v for k,v in row["translations"].items() if k in p["targets"]}
                original = old_segments.get(row["id"])
                if original and original["text"] != row["text"]:
                    row["translations"] = {lang:t for lang,t in row["translations"].items()
                                           if t != original["translations"].get(lang)}
            validate(p)
            p.update(revision=p["revision"]+1, updated=time.time(), status="idle", phase="Saved", error=None)
            p["outputs"] = {k:v for k,v in p["outputs"].items() if k in p["targets"] and signatures[k] == track_signature(p, k)}
            write(path, p)
            for old in set(old_outputs) - set(p["outputs"].values()):
                shutil.rmtree(path/"exports"/old, ignore_errors=True)
            return view(p, path)

    def begin(key, req, action, target=None, overwrite=False):
        path = folder(req, key)
        with locked(path):
            p = recover(path)
            if p["status"] == "running":
                raise HTTPException(409, "A project operation is already running.")
            if action == "dub-all" and not p["targets"]:
                raise HTTPException(422, "Add a target language before rendering all tracks.")
            if action not in {"transcribe","dub-all"} and (target not in p["targets"] or not p["segments"]):
                raise HTTPException(422, "Choose a project target and add or transcribe dialogue first.")
            reserve(req.state.owner)
            holder = lease(path)
            if not holder:
                release(req.state.owner)
                raise HTTPException(409, "The previous operation is finishing.")
            op = Operation(path)
            try:
                old_outputs = set(p["outputs"].values())
                op.cancel.unlink(missing_ok=True)
                op.stage("Waiting for the studio")
                p.update(status="running", phase="Waiting for the studio", error=None, updated=time.time())
                write(path, p)
                initial = view(p, path)
                def work():
                    try:
                        with tempfile.TemporaryDirectory(dir=path) as temp:
                            if action == "dub-all":
                                def checkpoint():
                                    op.check()
                                    with locked(path):
                                        p.update(revision=p["revision"]+1, updated=time.time())
                                        write(path, p)
                                if not p["segments"]:
                                    transcribe(op, p, Path(temp))
                                    checkpoint()
                                for lang in p["targets"]:
                                    op.check()
                                    if lang in p["outputs"]:
                                        continue
                                    translate(op, p, Path(temp), lang, False)
                                    checkpoint()
                                    render_track(op, p, Path(temp), lang, req, submit, settings, cancel_job)
                                    checkpoint()
                            elif action == "transcribe":
                                transcribe(op, p, Path(temp))
                            elif action == "translate":
                                translate(op, p, Path(temp), target, overwrite)
                            else:
                                render_track(op, p, Path(temp), target, req, submit, settings, cancel_job)
                        p.update(status="idle", phase={"transcribe":"Transcribed","translate":"Translated","render":"Export ready",
                                                       "dub-all":"All target exports ready"}[action])
                    except Interrupted:
                        p.update(status="idle", phase="Cancelled", error=None)
                    except Exception as exc:
                        logging.exception("Dubbing %s failed", action)
                        detail = exc.detail if isinstance(exc, HTTPException) else str(exc) if isinstance(exc, (ValueError, RuntimeError)) else "Check the studio host log and retry."
                        p.update(status="failed", phase="Processing failed", error=str(detail)[:360])
                    finally:
                        try:
                            with locked(path):
                                p.update(revision=p["revision"]+1, updated=time.time())
                                write(path, p)
                                for old in old_outputs - set(p["outputs"].values()):
                                    shutil.rmtree(path/"exports"/old, ignore_errors=True)
                        finally:
                            holder.close()
                            with count_lock:
                                running.pop(threading.current_thread(), None)
                            release(req.state.owner)
                thread = threading.Thread(target=work, name="dubbing-"+action, daemon=True)
                with count_lock:
                    running[thread] = op
                    try:
                        thread.start()
                    except Exception:
                        del running[thread]
                        raise
                return initial
            except Exception:
                holder.close()
                release(req.state.owner)
                raise

    @router.post("/{key}/transcribe", status_code=202)
    def start_transcribe(key: str, req: Request):
        return begin(key, req, "transcribe")

    @router.post("/{key}/translate", status_code=202)
    def start_translate(key: str, req: Request, target: str, overwrite: bool=False):
        return begin(key, req, "translate", target, overwrite)

    @router.post("/{key}/render", status_code=202)
    def start_render(key: str, req: Request, target: str):
        return begin(key, req, "render", target)

    @router.post("/{key}/dub-all", status_code=202)
    def start_all(key: str, req: Request):
        return begin(key, req, "dub-all")

    @router.post("/{key}/cancel")
    def cancel(key: str, req: Request):
        path = folder(req, key)
        with locked(path):
            p = recover(path)
            if p["status"] == "running":
                (path/".cancel").touch()
                (path/".progress").write_text("Cancelling", encoding="utf8")
            return view(p, path)

    @router.get("/{key}/source")
    def source(key: str, req: Request):
        path = folder(req, key)
        p = read(path)
        file = path/p["source"]
        mime = "audio/webm" if file.suffix == ".webm" and not p["has_video"] else media.MIME[file.suffix]
        return FileResponse(file, media_type=mime)

    @router.get("/{key}/preview.wav")
    def preview(key: str, req: Request):
        path = folder(req, key)
        read(path)
        return FileResponse(path/"preview.wav", media_type="audio/wav")

    def set_bed(path, p, staged=None, label=""):
        old = p.get("bed_file")
        obsolete = list(p["outputs"].values())
        if staged:
            file = path / ("bed-" + uuid.uuid4().hex + ".flac")
            staged.replace(file)
            p["bed_file"] = file.name
        else:
            p.pop("bed_file", None)
        p.update(has_bed=bool(staged), bed_name=label, outputs={}, revision=p["revision"]+1,
                 updated=time.time(), status="idle", phase="Music and effects updated", error=None)
        write(path, p)
        if old:
            try:
                (path/old).unlink(missing_ok=True)
            except PermissionError:
                pass  # Old audio may still be streaming to a second editor.
        for previous in obsolete:
            shutil.rmtree(path/"exports"/previous, ignore_errors=True)
        return view(p, path)

    @router.post("/{key}/bed")
    def upload_bed(key: str, req: Request, file: UploadFile = File(...)):
        path = folder(req, key)
        with locked(path):
            before = recover(path)
            if before["status"] == "running":
                raise HTTPException(409, "Finish the current operation before replacing the soundtrack.")
        size = file.file.seek(0, 2)
        file.file.seek(0)
        if not 0 < size <= MAX_BYTES:
            raise HTTPException(413, "Choose a music and effects file under 256 MiB.")
        ext = Path(file.filename or "").suffix.lower()
        if ext not in media.MIME:
            raise HTTPException(422, "Choose a supported music and effects audio file.")
        if not imports.acquire(False):
            raise HTTPException(429, "Two media imports are already running.")
        try:
            free_space(path.parent, size)
            with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
                file_path = Path(tmp)/("upload" + ext)
                staged = Path(tmp)/"bed.flac"
                with file_path.open("wb") as output:
                    shutil.copyfileobj(file.file, output, length=1024*1024)
                media.import_bed(file_path, staged)
                file_path.unlink()
                free_space(path.parent)
                with locked(path):
                    p = recover(path)
                    if p["status"] == "running" or p["revision"] != before["revision"]:
                        raise HTTPException(409, "The project changed during upload. Refresh it and retry.")
                    return set_bed(path, p, staged, Path(file.filename).name[:120])
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(422, str(exc)) from exc
        finally:
            imports.release()

    @router.get("/{key}/bed")
    def get_bed(key: str, req: Request):
        path = folder(req, key)
        p = read(path)
        if not p.get("has_bed"):
            raise HTTPException(404, "This project has no separate music and effects track.")
        return FileResponse(path/p["bed_file"], media_type="audio/flac")

    @router.delete("/{key}/bed")
    def remove_bed(key: str, req: Request):
        path = folder(req, key)
        with locked(path):
            p = recover(path)
            if p["status"] == "running":
                raise HTTPException(409, "Finish the current operation before removing the soundtrack.")
            return set_bed(path, p) if p.get("has_bed") else view(p, path)

    @router.get("/{key}/transcript.srt")
    def transcript(key: str, req: Request):
        p = read(folder(req, key))
        if not p["segments"]:
            raise HTTPException(409, "Transcribe the source or add dialogue before exporting subtitles.")
        return Response(media.srt(p["segments"]), media_type="application/x-subrip",
                        headers={"Content-Disposition": 'attachment; filename="transcript.srt"'})

    @router.get("/{key}/exports/{target}/{kind}")
    def export(key: str, target: str, kind: str, req: Request):
        path = folder(req, key)
        p = read(path)
        types = {"audio":("audio.wav","audio/wav"), "video":("video.mp4","video/mp4"), "srt":("captions.srt","application/x-subrip")}
        if target not in p["outputs"] or kind not in types:
            raise HTTPException(404, "Render the selected target first.")
        filename, mime = types[kind]
        file = path/"exports"/p["outputs"][target]/filename
        if not file.is_file():
            raise HTTPException(404, "This export is unavailable.")
        return FileResponse(file, media_type=mime, filename=f"{p['name']}-{target}{file.suffix}",
                            content_disposition_type="attachment" if kind == "srt" else "inline")

    @router.delete("/{key}")
    def delete(key: str, req: Request):
        path = folder(req, key)
        with locked(path):
            if recover(path)["status"] == "running":
                raise HTTPException(409, "Cancel the operation before deleting this project.")
            try:
                shutil.rmtree(path)
            except PermissionError:
                raise HTTPException(409, "Close the media preview and try deleting again.")
        return {"deleted":key}
    return router
