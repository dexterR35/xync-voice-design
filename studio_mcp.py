# /// script
# requires-python = ">=3.11"
# dependencies = ["mcp==1.26.0", "httpx>=0.27,<1"]
# ///
"""Local, stdio-only audio tools for an MCP client on the studio PC."""
import base64
import os
import re
import secrets
import tempfile
from typing import Literal
from uuid import uuid4
from pydantic import BaseModel
from pathlib import Path

import httpx
from mcp.server.fastmcp import FastMCP

studio = FastMCP("Xync Voice Design")
client = httpx.Client(base_url="http://127.0.0.1:7865", timeout=30, trust_env=False)
# Keep automation takes in their own private session across client restarts.
profile = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Formant" / "mcp-session"
profile.parent.mkdir(parents=True, exist_ok=True)
if not profile.exists():
    with tempfile.NamedTemporaryFile(mode="w", dir=profile.parent, delete=False) as handle:
        handle.write(secrets.token_hex(32))
    pending = Path(handle.name)
    try:
        os.link(pending, profile)
    except FileExistsError:
        pass
    finally:
        pending.unlink(missing_ok=True)
token = profile.read_text(encoding="ascii").strip()
if not re.fullmatch("[0-9a-f]{64}", token):
    raise RuntimeError("Invalid local MCP session file.")
client.cookies.set("formant_session", token)

def call(method, path, **kwargs):
    try:
        response = client.request(method, path, **kwargs)
    except httpx.ConnectError as exc:
        raise ValueError("Start the personal Xync Voice Design studio on this PC and retry.") from exc
    if response.is_error:
        raise ValueError(response.json().get("detail", "Studio request failed."))
    return response

def key(value):
    if not re.fullmatch("[0-9a-f]{32}", value):
        raise ValueError("Expected a studio job or recording ID.")
    return value

@studio.tool()
def voices(engine: str = "kokoro") -> list[dict]:
    """List voices that the selected local speech engine can use."""
    return call("GET", "/api/voices", params={"engine":engine}).json()

@studio.tool()
def render(text: str, voice: str, engine: str = "kokoro", transcript: str = "", speech_language: str = "auto",
           speed: float = 1.0) -> dict:
    """Queue a speech render. Poll job_status for the finished take."""
    return call("POST", "/api/jobs", json={"engine":engine,"voice":voice,"text":text,
                "transcript":transcript,"speech_language":speech_language,"speed":speed,"device":"auto"}).json()


@studio.tool()
def design_voice(description: str, text: str, language: str = "English") -> dict:
    """Queue a voice-design audition from a direction and a sample script of up to 280 characters."""
    return call("POST", "/api/jobs", json={"engine":"design", "direction":description, "text":text,
                "language":language, "device":"auto"}).json()


@studio.tool()
def save_designed_voice(audition_id: str, name: str, transcript: str) -> dict:
    """Publish a completed audition to this MCP session's voice library using its exact spoken words."""
    return call("POST", "/api/design/auditions/" + key(audition_id) + "/save",
                json={"name":name,"transcript":transcript}).json()


@studio.tool()
def job_status(job_id: str) -> dict:
    """Read queue position, engine progress or the completed take."""
    return call("GET", "/api/jobs/"+key(job_id)).json()

@studio.tool()
def cancel_job(job_id: str) -> dict:
    """Cancel a queued or running job submitted through this MCP session."""
    return call("DELETE", "/api/jobs/"+key(job_id)).json()

@studio.tool()
def get_audio(take_id: str, design_audition: bool = False):
    """Return a completed take or voice-design audition as WAV audio (up to 12 MiB)."""
    from mcp.types import AudioContent
    route = "/api/design/auditions/" + key(take_id) + "/audio" if design_audition else "/api/audio/" + key(take_id)
    with client.stream("GET", route) as response:
        response.raise_for_status()
        if int(response.headers.get("content-length",0)) > 12 * 2**20:
            raise ValueError("This take exceeds the 12 MiB MCP audio limit.")
        return AudioContent(type="audio", mimeType="audio/wav", data=base64.b64encode(response.read()).decode())

SpeechEngine = Literal["kokoro", "chatterbox", "turbo", "fish", "f5"]
ProjectType = Literal["narration", "dubbing"]


@studio.tool()
def models() -> list[dict]:
    """List local model packs with their IDs, purpose and installation status."""
    return call("GET", "/api/packs").json()


@studio.tool()
def prepare_model(engine: str) -> dict:
    """Queue a model download or verification. Poll job_status for completion."""
    return call("POST", "/api/packs", json={"engine":engine}).json()


class NarrationChapter(BaseModel):
    title: str
    text: str
    voice: str
    engine: SpeechEngine = "kokoro"
    speech_language: str = "auto"
    transcript: str = ""
    speed: float = 1.0


@studio.tool()
def create_narration(name: str, chapters: list[NarrationChapter], pause: float = 0.7) -> dict:
    """Create a chaptered narration draft. Use voices for IDs, then start_project to render."""
    return call("POST", "/api/production/books", json={"name":name, "pause":pause,
                "chapters":[c.model_dump() for c in chapters]}).json()


def local_media(filename, extensions):
    path = Path(filename)
    if not path.is_absolute() or path.anchor.startswith(chr(92)*2):
        raise ValueError("Choose an absolute local media path on the studio PC.")
    path = path.resolve(strict=True)
    if path.anchor.startswith(chr(92)*2) or path.suffix.lower() not in extensions or not path.is_file():
        raise ValueError("Choose a supported local media file.")
    if not 0 < path.stat().st_size <= 256 * 2**20:
        raise ValueError("Choose a nonempty media file up to 256 MiB.")
    return path


VIDEO = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi"}
AUDIO = {".wav", ".flac", ".mp3", ".m4a", ".ogg", ".opus", ".aac", ".aiff", ".aif"}


@studio.tool()
def create_dubbing(media_path: str, target_languages: list[str], source_language: str = "auto",
                   translator: Literal["qwen","argos"] = "qwen") -> dict:
    """Import an existing spoken video or audio file from this PC. Use language codes, then start_project."""
    if not target_languages or any(not re.fullmatch(r"[a-z]{2,3}(?:-[A-Za-z]{2,4})?", s) for s in target_languages):
        raise ValueError("Provide target language codes, for example es or fr.")
    path = local_media(media_path, VIDEO | AUDIO)
    with path.open("rb") as source:
        return call("POST", "/api/dubbing/projects", files={"file":(path.name, source)},
                    data={"source_language":source_language, "targets":",".join(target_languages),
                          "translator":translator}, timeout=360).json()


def project_path(project_type, project_id):
    group = "production/books" if project_type == "narration" else "dubbing/projects"
    return "/api/" + group + "/" + key(project_id)


@studio.tool()
def transcribe_dubbing(project_id: str) -> dict:
    """Transcribe a dubbing project. Poll project_status for its speaker IDs before casting voices."""
    return call("POST", project_path("dubbing", project_id) + "/transcribe", json={}).json()


@studio.tool()
def cast_dubbing_voice(project_id: str, speaker_id: str, target_language: str, engine: SpeechEngine,
                       voice: str, transcript: str = "") -> dict:
    """Choose a voice from voices(engine) for one speaker and target language in a dubbing project."""
    path = project_path("dubbing", project_id)
    project = call("GET", path).json()
    if target_language not in project["targets"]:
        raise ValueError("Choose a target language in the project.")
    speaker = next((row for row in project["speakers"] if row["id"] == speaker_id), None)
    if speaker is None:
        raise ValueError("Choose a speaker ID from project_status.")
    if not any(v["id"] == voice for v in voices(engine)):
        raise ValueError("Choose an available voice ID for this engine.")
    speaker["overrides"][target_language] = {"engine":engine,"voice":voice,"transcript":transcript}
    return call("PUT", path, json={"revision":project["revision"],"speakers":project["speakers"]}).json()


@studio.tool()
def start_project(project_type: ProjectType, project_id: str) -> dict:
    """Queue a narration render or transcribe, translate and render all dubbing targets."""
    operation = "render" if project_type == "narration" else "dub-all"
    return call("POST", project_path(project_type, project_id) + "/" + operation, json={}).json()


@studio.tool()
def project_status(project_type: ProjectType, project_id: str) -> dict:
    """Read project progress, errors, chapters or dialogue, and available exports."""
    return call("GET", project_path(project_type, project_id)).json()


@studio.tool()
def cancel_project(project_type: ProjectType, project_id: str) -> dict:
    """Stop the active narration or dubbing operation, keeping its project."""
    return call("POST", project_path(project_type, project_id) + "/cancel", json={}).json()


EXPORTS = Path.home() / "Xync exports"


def download(route, destination):
    with client.stream("GET", route, timeout=300) as response:
        response.raise_for_status()
        with destination.open("xb") as out:
            for chunk in response.iter_bytes(1024*1024):
                out.write(chunk)


def save_export(route, extension):
    EXPORTS.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=EXPORTS) as folder:
        tmp = Path(folder) / ("export" + extension)
        download(route, tmp)
        final = EXPORTS / (uuid4().hex + extension)
        tmp.replace(final)
    return str(final)


@studio.tool()
def save_take(take_id: str) -> str:
    """Save a completed recording as a local WAV for a video editor. Return its absolute path."""
    return save_export("/api/audio/" + key(take_id), ".wav")


@studio.tool()
def save_project_export(project_type: ProjectType, project_id: str, kind: str, target_language: str = "") -> str:
    """Save a finished narration (wav/m4b/zip) or dub (audio/video/srt and target language) on this PC."""
    path = project_path(project_type, project_id)
    if project_type == "narration" and kind in ("wav","m4b","zip"):
        return save_export(path + "/export/" + kind, "." + kind)
    if project_type == "dubbing" and kind in ("audio","video","srt") and re.fullmatch(r"[a-z]{2,3}(?:-[A-Za-z]{2,4})?", target_language):
        return save_export(f"{path}/exports/{target_language}/{kind}", {"audio":".wav","video":".mp4","srt":".srt"}[kind])
    raise ValueError("Choose an available project export format and target language.")


@studio.tool()
def narrate_video(video_path: str, take_id: str = "", narration_id: str = "") -> str:
    """Add a completed take or narration project to a local motion graphic. Replace the soundtrack, hold the final frame if needed, and export MP4."""
    if bool(take_id) == bool(narration_id):
        raise ValueError("Supply one completed take ID or one rendered narration project ID.")
    route = "/api/audio/" + key(take_id) if take_id else project_path("narration", narration_id) + "/export/wav"
    source = local_media(video_path, VIDEO)
    from dubbing_media import narrate_video as export_video
    EXPORTS.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=EXPORTS) as folder:
        wav, mp4 = (Path(folder)/name for name in ("voice.wav", "video.mp4"))
        download(route, wav)
        export_video(source, wav, mp4)
        final = EXPORTS / (uuid4().hex + ".mp4")
        mp4.replace(final)
    return str(final)


if __name__ == "__main__":
    studio.run(transport="stdio")

