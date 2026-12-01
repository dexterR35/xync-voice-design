"""Local studio API. A single server process schedules isolated engine workers."""
import base64
import binascii
import hashlib
import ipaddress
import json
import logging
import os
import random
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

import numpy as np
import soundfile as sf
from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import recording_library as library
from render_queue import Job, RenderQueue
from model_packs import PreparePack, catalog
from design_api import available_in, design_router, profile_metadata
from voice_catalog import DESIGN_LANGUAGES, CHATTER_LANGUAGES, KOKORO_GROUPS, native_voices, kokoro_references, references
from studio_compute import compute_slot

ROOT = Path(__file__).resolve().parent
TAKES, VOICES, SOURCES = (ROOT / name for name in ("takes", "voices", "performances"))
ENGINES = ROOT / "engines"
NAMES = {"default": "Studio Original", "podcast": "Podcast Host", "cinema": "Vintage Cinema", "storyteller": "Storyteller"}
HOST = os.getenv("STUDIO_HOST", "127.0.0.1").strip()
PORT = int(os.getenv("STUDIO_PORT", "7865"))
PASSWORD = os.getenv("STUDIO_PASSWORD", "")
TLS_CERT = os.getenv("STUDIO_TLS_CERT")
TLS_KEY = os.getenv("STUDIO_TLS_KEY")
if bool(TLS_CERT) != bool(TLS_KEY):
    raise RuntimeError("Set both STUDIO_TLS_CERT and STUDIO_TLS_KEY to enable HTTPS.")
LOCAL_ONLY = HOST in {"localhost", "127.0.0.1"}
if not LOCAL_ONLY:
    address = ipaddress.IPv4Address(HOST)
    if not any(address in ipaddress.ip_network(block) for block in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")) or not PASSWORD:
        raise RuntimeError("LAN hosting requires a private LAN IPv4 address and STUDIO_PASSWORD.")
ALLOWED_HOSTS = {f"{name}:{PORT}" for name in ({"localhost", "127.0.0.1"} if LOCAL_ONLY else {HOST})}
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
uploads = threading.BoundedSemaphore(3)
upload_commit = threading.Lock()
training_lock = threading.Lock()
training_process = None
gpu_lock = threading.Lock()
gpu_sample = (0, {})
# Lower bounds only. The worker's allocator determines whether a particular take fits.
MIN_FREE_GIB = {"chatterbox": 1, "turbo": 1, "f5": 1, "fish": 8, "applio": .5, "design": 3.5, "enhance": 2}


@asynccontextmanager
async def lifespan(_app):
    for folder in (TAKES, VOICES, SOURCES):
        folder.mkdir(exist_ok=True)
    queue.start()
    try:
        yield
    finally:
        shutdown_dubbing()
        shutdown_production()
        queue.close()


app = FastAPI(title="Xync Voice Design", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)


@app.get("/api/mcp-config", include_in_schema=False)
def mcp_config(req: Request):
    if not LOCAL_ONLY or not req.state.local:
        raise HTTPException(403, "Configure an MCP client on the studio host.")
    from studio_setup import uv_path
    return {"mcpServers": {"formant": {"command": str(uv_path()), "args": ["run", "--script", str(ROOT / "studio_mcp.py")]}}}


def authenticated(value):
    try:
        scheme, encoded = value.split(" ", 1)
        if scheme.lower() != "basic":
            return False
        user, password = base64.b64decode(encoded, validate=True).split(b":", 1)
        return secrets.compare_digest(password, PASSWORD.encode()) and user == b"studio"
    except (ValueError, binascii.Error):
        return False


@app.middleware("http")
async def local_access(req: Request, call_next):
    host = req.headers.get("host", "").lower()
    origin = req.headers.get("origin")
    if host not in ALLOWED_HOSTS or (origin and origin != req.url.scheme + "://" + host):
        return JSONResponse({"detail": "Open the configured studio address."}, 403)
    if req.method not in {"GET", "HEAD"} and req.headers.get("sec-fetch-site") == "cross-site":
        return JSONResponse({"detail": "Open the studio before changing a take."}, 403)
    if not LOCAL_ONLY and req.url.path != "/api/health" and not authenticated(req.headers.get("authorization", "")):
        return JSONResponse({"detail": "Enter the studio password."}, 401,
                            headers={"WWW-Authenticate": 'Basic realm="Xync Voice Design", charset="UTF-8"'})
    if req.method in {"POST", "PUT", "PATCH"}:
        limit = {"/api/voices": 12_100_000, "/api/performance": 40_100_000}.get(req.url.path, 128_000)
        if req.method == "POST" and (req.url.path == "/api/dubbing/projects"
                                      or re.fullmatch(r"/api/dubbing/projects/[0-9a-f]{32}/bed", req.url.path)):
            limit = 257 * 1024**2
        elif req.url.path.startswith(("/api/dubbing/projects/", "/api/production/")):
            limit = 2 * 1024**2
        length = req.headers.get("content-length", "")
        if not re.fullmatch(r"[0-9]{1,12}", length) or req.headers.get("transfer-encoding"):
            return JSONResponse({"detail": "A fixed request size is required."}, 411)
        if int(length) > limit:
            return JSONResponse({"detail": "This upload exceeds the studio size limit."}, 413)
    req.state.local = req.client is not None and req.client.host in {"127.0.0.1", "::1", HOST}
    token = req.cookies.get("formant_session", "")
    fresh = not re.fullmatch("[a-f0-9]{64}", token)
    if fresh:
        token = secrets.token_hex(32)
    req.state.owner = hashlib.sha256(token.encode()).hexdigest()
    response = await call_next(req)
    if fresh and req.url.path != "/api/health":
        response.set_cookie("formant_session", token, httponly=True, secure=bool(TLS_CERT),
                            samesite="strict", max_age=31536000)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                                                   "media-src 'self' blob:; img-src 'self' data:; object-src 'none'; "
                                                   "base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
    if req.url.path == "/dubbing.html":
        response.headers["Content-Security-Policy"] += "; connect-src 'self' https:"
    if req.url.path.startswith("/api/") or req.url.path == "/" or req.url.path.endswith(".html"):
        response.headers["Cache-Control"] = "no-store"
    return response


class Settings(BaseModel):
    speech_language: str = Field(default="auto", max_length=12)
    engine: str = Field(default="chatterbox", pattern="^(chatterbox|turbo|kokoro|f5|fish|applio|design|enhance)$")
    direction: str = Field(default="", max_length=1000)
    language: str = Field(default="English", max_length=32)
    transcript: str = Field(default="", max_length=4000)
    speed: float = Field(default=1, ge=.5, le=2)
    steps: int = Field(default=32, ge=8, le=64)
    pitch: int = Field(default=0, ge=-24, le=24)
    source: str = Field(default="", max_length=64)
    text: str = Field(min_length=1, max_length=5000)
    voice: str = Field(default="default", max_length=255)
    device: str = Field(default="auto", pattern="^(cuda|cpu|auto)$")
    exaggeration: float = Field(default=.5, ge=0, le=2)
    cfg_weight: float = Field(default=.5, ge=0, le=1)
    temperature: float = Field(default=.8, ge=.05, le=1.5)
    repetition_penalty: float = Field(default=1.2, ge=1, le=2)
    min_p: float = Field(default=.05, ge=0, le=1)
    top_p: float = Field(default=1, gt=0, le=1)
    seed: int = Field(default=-1, ge=-1, le=2147483647)
    # Enhance: denoising strength applied before the waveform is regenerated.
    strength: float = Field(default=.1, ge=0, le=1)


def gpu_info():
    global gpu_sample
    with gpu_lock:
        if time.monotonic() - gpu_sample[0] < 3 and gpu_sample[1]:
            return gpu_sample[1]
        info = dict(cuda=False, gpu="CPU", used=0, total=0)
        try:
            result = subprocess.run(["nvidia-smi", "--id=0", "--query-gpu=name,memory.used,memory.total",
                                     "--format=csv,noheader,nounits"], capture_output=True, text=True,
                                    timeout=3, creationflags=NO_WINDOW, check=True)
            name, used, total = result.stdout.strip().rsplit(",", 2)
            info = dict(cuda=True, gpu=name.strip(), used=round(float(used)/1024, 1), total=round(float(total)/1024, 1))
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
        gpu_sample = time.monotonic(), info
        return info


@app.get("/api/health")
def health():
    return {"studio": "formant", "api": 2}


@app.get("/api/status")
def status(req: Request):
    info = gpu_info()
    with queue.changed:
        job = queue.active
        external = False
        if not job:
            with compute_slot(wait=False) as available:
                external = not available
        return {**info, "waiting": len(queue.pending), "local": req.state.local, "external":external,
                "device": job.device if job else None, "phase": job.current_phase() if job else
                ("Another studio task is using the host" if external else "Idle"),
                "started": job.started if job else None}


def private(root, req):
    return root / "private" / req.state.owner


app.include_router(library.catalog_router(lambda req: private(TAKES, req)))
app.include_router(design_router(lambda req: private(TAKES, req) / "design",
                                 lambda req: private(VOICES, req), upload_commit))


def checked_id(key):
    if not re.fullmatch("[a-z0-9_-]{1,64}", key):
        raise HTTPException(400, "Invalid identifier.")
    return key


def stored(root, req, key, ext):
    filename = checked_id(key) + ext
    path = private(root, req) / filename
    if not path.is_file() and req.state.local:
        path = root / filename
    if not path.is_file():
        raise HTTPException(404, "Recording no longer available in this browser.")
    return path


def builtin_voice(path):
    return path.is_file() and not re.fullmatch("[a-f0-9]{32}", path.stem)


def voice_options(req, engine):
    if engine == "design":
        return [{"id": "default", "name": "Designed voice"}]
    if engine == "applio":
        from rvc_library import voices as rvc_voices
        return rvc_voices(ENGINES / "applio/models")
    result = []
    if engine == "fish":
        result.append({"id": "default", "name": "Unprompted voice", "detail": "Model default", "url": "/fish-preview.wav"})
    if engine in {"f5", "fish"}:
        ref = ENGINES / "f5/ref.wav"
        transcript = ref.with_suffix(".txt")
        if ref.is_file() and transcript.is_file():
            result.append({"id": "f5-nature", "name": "Nature narrator", "url": "/api/voices/f5-nature",
                           "path": str(ref), "transcript": transcript.read_text(encoding="utf8").strip()})
    elif engine == "kokoro":
        result.extend(native_voices())
    else:
        result.append({"id": "default", "name": NAMES["default"], "url": "/turbo-preview.wav" if engine == "turbo" else "/original.wav"})
    legacy = [p for p in VOICES.glob("*.wav") if req.state.local or builtin_voice(p)]
    for p in sorted(legacy + list(private(VOICES, req).glob("*.wav"))):
        if engine == "turbo":
            try:
                if sf.info(p).duration <= 5:
                    continue
            except (OSError, RuntimeError):
                continue
        title = p.with_suffix(".txt")
        name = NAMES.get(p.stem) or (title.read_text(encoding="utf8").strip() if title.is_file() else p.stem.title())
        profile = profile_metadata(p)
        if not available_in(profile, engine):
            continue
        result.append({"id": p.stem, "name": name, "url": "/api/voices/" + p.stem, "path": str(p),
                       "removable": p.parent == private(VOICES, req), **profile,
                       **({"detail": "Designed voice · " + profile["language"]} if profile else {})})
    result.extend(kokoro_references() if engine == "kokoro" else references(engine))
    return result


@app.get("/api/voices")
def voices(req: Request, engine: str = "chatterbox"):
    return [dict({k: v for k, v in item.items() if k != "path"}, uses_reference=bool(item.get("path")))
            for item in voice_options(req, engine)]


@app.get("/api/voices/{key}")
def reference(key: str, req: Request):
    p = VOICES / (checked_id(key) + ".wav")
    if key == "f5-nature":
        p = ENGINES / "f5/ref.wav"
    elif key.startswith(("library-", "designed-")):
        item = next((entry for entry in references("fish") if entry["id"] == key), None)
        if not item:
            raise HTTPException(404, "Reference missing.")
        p = Path(item["path"])
    elif not builtin_voice(p):
        p = stored(VOICES, req, key, ".wav")
    if not p.is_file():
        raise HTTPException(404, "Reference missing.")
    return FileResponse(p, media_type="audio/wav")


def save_audio(req, upload, reference):
    folder = private(VOICES if reference else SOURCES, req)
    minimum, maximum, limit = (3, 30, 12_000_000) if reference else (0, 300, 40_000_000)
    if not uploads.acquire(False):
        raise HTTPException(429, "The studio is receiving recordings. Retry shortly.")
    key = uuid.uuid4().hex
    temp, label = folder / (key + ".part"), folder / (key + ".txt")
    try:
        folder.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(folder).free < 512 * 1024**2:
            raise HTTPException(507, "The studio host needs more free disk space.")
        if upload.file.seek(0, 2) > limit:
            raise ValueError()
        upload.file.seek(0)
        with sf.SoundFile(upload.file) as src:
            duration = src.frames / src.samplerate
            if (src.format not in {"WAV", "WAVEX", "FLAC"} or not 1 <= src.channels <= 2 or
                    not 8000 <= src.samplerate <= 192000 or not minimum <= duration <= maximum or src.frames < 1):
                raise ValueError()
            with sf.SoundFile(temp, mode="w", samplerate=src.samplerate, channels=src.channels,
                              format="WAV", subtype="PCM_16") as out:
                for block in src.blocks(blocksize=65536, dtype="float32"):
                    if not np.isfinite(block).all():
                        raise ValueError()
                    out.write(block)
                if out.frames != src.frames:
                    raise ValueError()
        name = Path(upload.filename or ("My voice" if reference else "Recording")).stem[:70]
        with upload_commit:
            size = sum(p.stat().st_size for p in folder.glob("*.wav"))
            if size + temp.stat().st_size > 512 * 1024**2:
                raise HTTPException(413, "Recording storage is full. Remove an unused recording, then retry.")
            label.write_text(name, encoding="utf8")
            temp.replace(folder / (key + ".wav"))
        return {"id": key, "name": name, "url": ("/api/voices/" if reference else "/api/performance/") + key}
    except (ValueError, sf.LibsndfileError, ZeroDivisionError):
        raise HTTPException(400, "Choose a 3–30 second WAV or FLAC under 12 MB." if reference else
                            "Choose a WAV or FLAC up to five minutes and 40 MB.")
    finally:
        temp.unlink(missing_ok=True)
        if not (folder / (key + ".wav")).exists():
            label.unlink(missing_ok=True)
        uploads.release()


@app.post("/api/voices")
def upload_voice(req: Request, file: UploadFile = File(...)):
    return save_audio(req, file, True)


@app.post("/api/performance")
def upload_source(req: Request, file: UploadFile = File(...)):
    return save_audio(req, file, False)


@app.get("/api/performance")
def saved_sources(req: Request):
    sources = []
    owned = private(SOURCES, req)
    recordings = list(owned.glob("*.wav"))
    if req.state.local:
        recordings.extend(SOURCES.glob("*.wav"))
    for p in recordings:
        try:
            label = p.with_suffix(".txt")
            sources.append((p.stat().st_mtime, {"id": p.stem,
                "name": label.read_text(encoding="utf8") if label.exists() else "Recording " + p.stem[:8],
                "url": "/api/performance/" + p.stem, "removable": p.parent == owned}))
        except FileNotFoundError:
            continue
    return [source for _, source in sorted(sources, key=lambda item: item[0], reverse=True)]


@app.get("/api/performance/{key}")
def source_audio(key: str, req: Request):
    return FileResponse(stored(SOURCES, req, key, ".wav"), media_type="audio/wav")


def delete_upload(folder, key, req):
    path = private(folder, req) / (checked_id(key) + ".wav")
    with queue.changed:
        if not path.is_file():
            raise HTTPException(404, "This recording is outside your private library.")
        for job in queue.jobs.values():
            if not job.done.is_set() and str(path) in (job.voice.get("input"), job.voice.get("path")):
                raise HTTPException(409, "A pending render uses this recording. Finish or cancel it first.")
        try:
            with upload_commit:
                path.unlink()
                path.with_suffix(".txt").unlink(missing_ok=True)
                path.with_suffix(".profile.json").unlink(missing_ok=True)
        except PermissionError:
            raise HTTPException(409, "The recording is in use. Stop playback and try again.")
    return {"deleted": key}


@app.delete("/api/performance/{key}")
def delete_source(key: str, req: Request):
    return delete_upload(SOURCES, key, req)


@app.delete("/api/voices/{key}")
def delete_voice(key: str, req: Request):
    return delete_upload(VOICES, key, req)


@app.get("/api/history")
def history(req: Request):
    return library.legacy_list(private(TAKES,req), req.state.local, "studio")


@app.delete("/api/history/{key}")
def delete(key: str, req: Request):
    return library.discard(private(TAKES,req), req.state.local, key, "studio")


@app.get("/api/audio/{key}")
def audio(key: str, req: Request):
    try:
        path = stored(TAKES, req, key, ".json").with_suffix(".wav")
    except HTTPException as exc:
        if exc.status_code != 404:
            raise
        _, _, path = library.recording(private(TAKES, req), key, req.state.local)
    if not path.is_file():
        raise HTTPException(404, "Recording missing.")
    return FileResponse(path, media_type="audio/wav")


def kill_worker(proc):
    if proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True,
                       creationflags=NO_WINDOW, timeout=20)
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    if proc.poll() is None:
        proc.kill()
    proc.wait(timeout=15)


def run_child(command, cwd, log, job, timeout, cpu=False, setup_progress=None):
    env = {k: v for k, v in os.environ.items() if k != "STUDIO_PASSWORD"}
    env.update(PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
    if setup_progress:
        env["STUDIO_SETUP_PROGRESS"] = str(setup_progress)
    if cpu:
        env["CUDA_VISIBLE_DEVICES"] = "-1"
    job.check()
    with log.open("wb") as stream:
        proc = subprocess.Popen(command, cwd=cwd, env=env, stdout=stream, stderr=subprocess.STDOUT,
                                creationflags=NO_WINDOW, start_new_session=os.name != "nt")
        deadline = time.monotonic() + timeout
        try:
            while proc.poll() is None:
                job.check()
                if time.monotonic() >= deadline:
                    raise HTTPException(504, "The engine exceeded its time limit.")
                job.stop.wait(.2)
            job.check()
            return proc.returncode
        finally:
            kill_worker(proc)


def failure(log, message):
    with log.open("rb") as stream:
        stream.seek(max(0, stream.seek(0, 2) - 5000))
        logging.error("%s\n%s", message, stream.read().decode("utf8", "replace"))
    filename = "engine.log" if PORT == 7865 else f"engine-{PORT}.log"
    return HTTPException(503, message + f" See the studio host's {filename} for details.")


def render(job):
    settings = job.settings
    engine = settings.engine
    if isinstance(settings, PreparePack):
        job.phase = "Waiting to prepare " + engine
        with compute_slot(job.check), tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "setup.log"
            job.progress = Path(tmp) / "progress.txt"
            try:
                command = [sys.executable, ROOT / "studio_setup.py", engine]
                if engine == "dubbing":
                    command.append("--preload")
                if run_child(command, ROOT, log, job, 7200, setup_progress=job.progress):
                    raise failure(log, f"Could not prepare {engine}.")
                queue.prepared(job)
            finally:
                job.progress = None
        return
    directory = job.directory
    directory.mkdir(parents=True, exist_ok=True)
    output = directory / (job.id + ".wav")
    meta = output.with_suffix(".json")
    pending = output.with_suffix(".tmp")
    folder = ENGINES / ("chatterbox" if engine == "turbo" else engine)
    runner = ROOT / "chatter_worker.py" if engine in {"turbo", "chatterbox"} else folder / "run.py"
    executable = folder / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    seed = settings.seed if settings.seed >= 0 else random.SystemRandom().randrange(2**31)
    payload = {**settings.model_dump(), "seed": seed, "output": str(output),
               "voice_path": job.voice.get("path", ""), "transcript": job.voice.get("transcript", settings.transcript)}
    if engine == "applio":
        payload.update(input=job.voice["input"], model=job.voice.get("model", settings.voice), sid=job.voice.get("sid", 0))
    if engine == "enhance":
        payload["input"] = job.voice["input"]
    job.phase = "Waiting for the studio compute slot"
    try:
        with compute_slot(job.check), tempfile.TemporaryDirectory() as tmp:
            if shutil.disk_usage(directory).free < 512 * 1024**2:
                raise HTTPException(507, "The studio host needs more free disk space before rendering.")
            temp = Path(tmp)
            job.phase = f"Checking {engine} runtime and model files"
            log = temp / "engine.log"
            job.progress = temp / "setup-progress.txt"
            setup = [sys.executable, str(ROOT / "studio_setup.py"), engine]
            if engine == "applio":
                setup.extend(["--voice", payload["model"]])
            if run_child(setup, ROOT, log, job, 7200,
                         setup_progress=job.progress):
                raise failure(log, f"Could not prepare {engine}. Check internet access and free disk space.")
            path = temp / "job.json"
            progress = temp / "progress.txt"
            payload["progress"] = str(progress)
            error_file = temp / "user-error.txt"
            payload["error_file"] = str(error_file)
            fallback = None
            effective = "cpu"
            conversion = engine == "kokoro" and bool(job.voice.get("path"))
            if conversion:
                setup = [sys.executable, ROOT / "studio_setup.py", "chatterbox"]
                if run_child(setup, ROOT, log, job, 7200, setup_progress=job.progress):
                    raise failure(log, "Could not prepare the reference voice converter.")
                language = settings.speech_language
                if language == "auto":
                    language = {"French":"fr-fr","Spanish":"es","Italian":"it"}.get(job.voice.get("language"), "en-us")
                group = next(group for group in KOKORO_GROUPS.values() if group[1] == language)
                candidates = group[2].split()
                payload["base_voice"] = next((v for v in candidates if (v[1] == "f") == (job.voice.get("gender", "Female") == "Female")), candidates[0])
                payload["output"] = str(temp / "spoken.wav")
            if (engine != "kokoro" or conversion) and settings.device != "cpu":
                gpu = gpu_info()
                if not gpu["cuda"]:
                    fallback = "NVIDIA was unavailable. Rendered on CPU."
                elif gpu.get("total") and gpu["total"] - gpu["used"] < MIN_FREE_GIB.get(engine, 1):
                    fallback = "The GPU had too little free memory to load the model. Rendered on CPU."
                else:
                    effective = "cuda"
            while True:
                job.device = effective
                payload["device"] = "cpu" if conversion else effective
                job.phase = f"Loading {engine} on {effective.upper()}"
                path.write_text(json.dumps(payload), encoding="utf8")
                job.progress = progress
                if not conversion or not (temp / "spoken.wav").exists():
                    code = run_child([str(executable), str(runner), str(path)], folder, log, job, 3600, conversion or effective == "cpu")
                else:
                    code = 0
                if conversion and not code:
                    job.phase = "Matching the selected reference voice"
                    vc = ENGINES / "chatterbox"
                    path.write_text(json.dumps({**payload, "source_audio":str(temp/"spoken.wav"), "output":str(output),
                                                "device":effective}), encoding="utf8")
                    code = run_child([str(vc/".venv/Scripts/python.exe"), str(ROOT/"reference_worker.py"), str(path)],
                                     vc, log, job, 3600, effective == "cpu")
                job.progress = None
                if code == 75 and effective == "cuda":
                    effective = "cpu"
                    fallback = "The NVIDIA worker could not run this take. Retried on CPU."
                    output.unlink(missing_ok=True)
                    progress.unlink(missing_ok=True)
                    continue
                if code or not output.is_file():
                    if error_file.is_file():
                        raise HTTPException(422, error_file.read_text(encoding="utf8")[:400])
                    raise failure(log, f"{engine} failed on {effective.upper()}.")
                break
            info = sf.info(output)
            if info.frames < 1 or info.format not in {"WAV", "WAVEX"}:
                raise HTTPException(500, "Engine produced an empty or invalid recording.")
            take = {**settings.model_dump(), "device": effective, "requested_device": settings.device, "seed": seed,
                    "id": job.id, "voice_name": job.voice["name"], "duration": info.duration,
                    "created": time.time(), "sr": info.samplerate}
            if fallback:
                take["fallback"] = fallback
            if engine == "enhance":
                # An enhanced take keeps its source's identity so it sorts, filters and reuses like the original.
                source = job.voice["source"]
                take.update({key: source[key] for key in ("engine", "voice", "speech_language", "language", "text",
                                                          "exaggeration", "cfg_weight", "temperature", "top_p",
                                                          "repetition_penalty", "min_p", "speed", "steps")
                             if key in source}, enhanced=True, enhanced_from=job.voice["source_id"],
                            enhance_seed=seed, seed=source.get("seed", seed))
            pending.write_text(json.dumps(take), encoding="utf8")
            home = TAKES / "private" / job.owner
            kind = "design" if engine == "design" else "studio"
            public_take = job.directory == (home if kind == "studio" else home / kind)
            queue.publish(job, take, pending, meta,
                          (lambda: library.index_take(home, kind, take, output)) if public_take else None)
    finally:
        job.progress = None
        pending.unlink(missing_ok=True)
        if job.take is None:
            output.unlink(missing_ok=True)


queue = RenderQueue(render)


@app.get("/api/packs")
def model_packs():
    return catalog()


@app.post("/api/packs", status_code=202)
def prepare_pack(req: Request, settings: PreparePack):
    if not LOCAL_ONLY or not req.state.local:
        raise HTTPException(403, "Open the personal studio on the host PC to prepare a pack.")
    return queue.snapshot(queue.submit(Job(req.state.owner, settings, {}, None)))


def submit(req, s, directory=None):
    from engine_runtime import prepare_script
    languages = CHATTER_LANGUAGES if s.engine == "chatterbox" else (
        [v[1] for v in KOKORO_GROUPS.values()] if s.engine == "kokoro" else ["en"] if s.engine == "turbo" else [])
    if s.speech_language != "auto" and s.speech_language not in languages:
        raise HTTPException(422, "Choose a supported spoken language for this engine.")
    if s.engine == "design":
        if not s.direction.strip() or s.language not in DESIGN_LANGUAGES or len(s.text) > 280:
            raise HTTPException(400, "Enter a voice description, choose a supported language, and use up to 280 script characters.")
        if directory is None:
            directory = private(TAKES, req) / "design"
        if directory.exists() and sum(p.stat().st_size for p in directory.glob("*.wav")) >= 512 * 2**20:
            raise HTTPException(413, "Audition storage is full. Move an unused audition to Trash and delete it there to free space.")
    if not s.text.strip():
        raise HTTPException(400, "Enter a script or performance title.")
    if s.engine == "fish" and not (.1 <= s.temperature <= 1 and .1 <= s.top_p <= 1):
        raise HTTPException(400, "For Fish Speech, set temperature and top-p between 0.1 and 1.")
    try:
        prepare_script(s.engine, s.text)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    chosen = next((v for v in voice_options(req, s.engine) if v["id"] == s.voice), None)
    if not chosen:
        raise HTTPException(400, "Choose an available voice or trained model for this engine.")
    if s.engine in {"fish", "f5"} and chosen.get("path") and not (chosen.get("transcript") or s.transcript.strip()):
        raise HTTPException(400, "Enter the exact words spoken in the reference.")
    if s.engine == "turbo" and chosen.get("path") and sf.info(chosen["path"]).duration <= 5:
        raise HTTPException(400, "Turbo needs a voice reference longer than five seconds.")
    if s.engine == "applio":
        chosen["input"] = str(stored(SOURCES, req, s.source, ".wav"))
    with queue.changed:
        for field in ("input", "path"):
            if chosen.get(field) and not Path(chosen[field]).is_file():
                raise HTTPException(404, "The selected recording was removed. Choose another.")
        return queue.submit(Job(req.state.owner, s, chosen, directory if directory is not None else private(TAKES, req)))


class EnhanceRequest(BaseModel):
    id: str = Field(pattern="^[0-9a-f]{32,64}$")
    device: str = Field(default="auto", pattern="^(cuda|cpu|auto)$")
    strength: float = Field(default=.1, ge=0, le=1)


@app.post("/api/enhance", status_code=202)
def enhance_take(req: Request, body: EnhanceRequest):
    home = private(TAKES, req)
    source, kind, audio = library.recording(home, body.id, req.state.local)
    if kind != "studio":
        raise HTTPException(400, "Enhance works on Voice studio takes.")
    if source.get("enhanced"):
        raise HTTPException(400, "This take is already enhanced.")
    settings = Settings(engine="enhance", text=(source.get("text") or "Enhanced take")[:5000],
                        device=body.device, strength=body.strength)
    voice = {"name": source.get("voice_name", "Recording"), "input": str(audio), "source": source, "source_id": body.id}
    with queue.changed:
        return queue.snapshot(queue.submit(Job(req.state.owner, settings, voice, home)))


@app.post("/api/jobs", status_code=202)
def create_job(req: Request, settings: Settings):
    return queue.snapshot(submit(req, settings))


@app.get("/api/jobs/{key}")
def get_job(key: str, req: Request):
    return queue.snapshot(queue.owned(req.state.owner, key))


@app.delete("/api/jobs/{key}")
def cancel_job(key: str, req: Request):
    return queue.cancel(queue.owned(req.state.owner, key))


@app.post("/api/generate")
def generate(req: Request, settings: Settings):
    job = submit(req, settings)
    job.done.wait()
    if job.take:
        return job.take
    if job.status == "cancelled":
        raise HTTPException(409, "Generation stopped.")
    raise HTTPException(job.error_code, job.error)


@app.post("/api/stop")
def stop(req: Request):
    with queue.changed:
        job = next((j for j in queue.jobs.values() if j.owner == req.state.owner and not j.done.is_set()), None)
        if job:
            queue.cancel(job)
        return {"stopped": bool(job)}


@app.post("/api/unload")
def release():
    return {"released": queue.active is None}


@app.post("/api/training")
def start_training(req: Request):
    global training_process
    if not req.state.local:
        raise HTTPException(403, "Open training on the studio host computer.")
    folder = ENGINES / "applio"
    url = "http://127.0.0.1:6969"

    def ready():
        try:
            with build_opener(ProxyHandler({})).open(url + "/config", timeout=2) as response:
                title = json.load(response).get("title", "")
        except (ValueError, OSError):
            return False
        if title == "Formant · Applio training · Studio v2":
            return True
        raise HTTPException(409, "Port 6969 is serving a different training panel. Close it on the host and open training again.")

    with training_lock:
        if ready():
            return {"url": url}
        if training_process is None or training_process.poll() is not None:
            env = {k: v for k, v in os.environ.items() if k != "STUDIO_PASSWORD"}
            with (folder / "training.log").open("w", encoding="utf8") as log:
                result = subprocess.run([sys.executable, str(ROOT / "studio_setup.py"), "applio"],
                                        cwd=ROOT, stdout=log, stderr=log, timeout=7200, creationflags=NO_WINDOW, env=env)
                if result.returncode:
                    raise HTTPException(503, "Training setup failed. See engines/applio/training.log.")
                training_process = subprocess.Popen([str(folder / ".venv/Scripts/python.exe"), str(folder / "train_ui.py")],
                                                    cwd=folder, stdout=log, stderr=log, creationflags=NO_WINDOW, env=env)
        for _ in range(120):
            if ready():
                return {"url": url}
            if training_process.poll() is not None:
                break
            time.sleep(.5)
        raise HTTPException(503, "Training panel could not start. See engines/applio/training.log.")


class Assist(BaseModel):
    text: str = Field(min_length=1, max_length=5000)
    action: str = Field(pattern="^(Summarize|Polish for speech|Performance notes)$")


assistant_lock = threading.Lock()


@app.post("/api/assist")
def assist(s: Assist):
    import local_assistant
    prompts = {"Summarize": "Summarize this script in two sentences.",
               "Polish for speech": "Rewrite this script for natural spoken delivery. Keep its meaning and language.",
               "Performance notes": "Give three concise voice direction notes for performing this script."}
    body = {"model": local_assistant.MODEL, "keep_alive": 0, "think": False, "stream": False,
            "options": {"num_ctx": 8192, "num_predict": 2048},
            "messages": [{"role": "system", "content": prompts[s.action] + " Return only the result."},
                         {"role": "user", "content": s.text}]}
    if not assistant_lock.acquire(False):
        raise HTTPException(429, "The script assistant is busy. Try again shortly.")
    try:
        local_assistant.prepare()
        with compute_slot():
            result = local_assistant.chat(body, timeout=600)
        return {"result": result["message"]["content"]}
    except (OSError, RuntimeError, ValueError, KeyError):
        logging.exception("Script assistant failed")
        raise HTTPException(503, "Could not prepare or run the local script assistant. Check free disk space, first-use internet access and engine.log.")
    finally:
        assistant_lock.release()


from dubbing import dubbing_router, shutdown_dubbing
from production import production_router, shutdown_production
app.include_router(production_router(submit, Settings, lambda job: queue.cancel(job)))
app.include_router(dubbing_router(submit, Settings, lambda job: queue.cancel(job), gpu_info))
app.mount("/", StaticFiles(directory=ROOT / "static", html=True), name="studio")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=HOST, port=PORT, proxy_headers=False, ssl_certfile=TLS_CERT, ssl_keyfile=TLS_KEY)
