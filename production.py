"""Private narration projects with chapter cast, resumable renders and audiobook export."""
import hashlib
import json
import logging
import re
import shutil
import tempfile
import threading
import uuid
from pathlib import Path

import soundfile as sf
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from recording_library import project_record
import dubbing_media as media
from dubbing import Interrupted, Operation, free_space, lease, locked, read, recover, write
from studio_setup import setup_lock

PROJECTS = Path(__file__).resolve().parent / "production-projects"
jobs = threading.BoundedSemaphore(8)
running = {}
running_guard = threading.Lock()


def shutdown_production():
    with running_guard:
        active = list(running.items())
        for path, _ in active:
            (path / ".cancel").touch()
    for _, worker in active:
        worker.join()


class Chapter(BaseModel):
    title: str = Field(min_length=1, max_length=100)
    text: str = Field(max_length=5000)
    engine: str = Field(default="turbo", pattern="^(turbo|chatterbox|f5|fish|kokoro)$")
    voice: str = Field(default="default", min_length=1, max_length=255)
    transcript: str = Field(default="", max_length=4000)
    speech_language: str = Field(default="auto", max_length=12)
    speed: float = Field(default=1, ge=.5, le=2)


class Book(BaseModel):
    name: str = Field(default="Untitled narration", min_length=1, max_length=120)
    chapters: list[Chapter] = Field(min_length=1, max_length=100)
    pause: float = Field(default=.7, ge=0, le=10, allow_inf_nan=False)
    revision: int = Field(default=0, ge=0)


def folder(req, key):
    if not re.fullmatch("[a-f0-9]{32}", key):
        raise HTTPException(404, "Narration project not found.")
    return PROJECTS / req.state.owner / key


def synthesis_fields(chapter):
    # Match the original cache keys, including older projects without an explicit language.
    return {k:v for k,v in chapter.items() if k != "title" and (k != "speech_language" or v != "auto")}


def chapter_key(chapter):
    return hashlib.sha256(json.dumps(synthesis_fields(chapter), sort_keys=True).encode()).hexdigest()


def view(p, path, regenerated=()):
    result = {k:v for k,v in p.items() if k != "output"}
    url = "/api/production/books/" + p["id"]
    result["downloads"] = {ext:url + "/export/" + ext for ext in ("wav","m4b","zip")} if p.get("output") else {}
    if p.get("output"):
        master = path / p["output"] / "book.wav"
        if master.is_file():
            result["master_id"] = project_record(path, "master", master, {
                "title":p["name"], "text":"\n".join(c["text"] for c in p["chapters"]),
                "name":p["name"], "chapters":p["chapters"], "pause":p["pause"], "duration":sf.info(master).duration})
            if not result["master_id"]:
                result["downloads"] = {}
    result["recordings"] = []
    for number, chapter in enumerate(p["chapters"], 1):
        digest = chapter_key(chapter)
        audio = path / "cache" / (digest + ".wav")
        if audio.is_file():
            key = project_record(path, "chapter", audio, {**chapter, "number":number, "name":p["name"], "duration":sf.info(audio).duration}, regenerate=number in regenerated)
            if not key:
                continue
            result["recordings"].append({"id":key, "chapter":number, "title":chapter["title"], "engine":chapter["engine"],
                                         "voice":chapter["voice"], "duration":sf.info(audio).duration,
                                         "url":url + "/audio/" + digest})
    if p["status"] == "running":
        try:
            result["phase"] = (path / ".progress").read_text(encoding="utf8") or p["phase"]
        except (OSError, UnicodeError):
            pass
    return result


def escape_meta(title):
    return re.sub(r"([\\=;#])", r"\\\1", title.replace("\n", " ").replace("\r", " "))


def assemble(chapters, files, pause, directory, check, owner_root=None):
    import numpy as np
    import zipfile
    lengths = [sf.info(file).duration for file in files]
    duration = sum(lengths) + pause * max(0, len(files) - 1)
    if duration > 4 * 3600:
        raise ValueError("A single audiobook can contain up to four hours. Divide this project into volumes.")
    # Allow for the PCM master, archived tracks, temporary resample and AAC export.
    estimated_bytes = int(duration * 208_000 + max(lengths) * 96_000)
    if owner_root is not None:
        free_space(owner_root, estimated_bytes, kind="narration", limit=8 * 1024**3)
    if shutil.disk_usage(directory.parent).free < estimated_bytes + 512 * 1024**2:
        raise RuntimeError("The host needs more free space to assemble this audiobook.")
    directory.mkdir()
    timeline = [";FFMETADATA1"]
    wav = directory / "book.wav"
    with sf.SoundFile(wav, "w", 48000, 1, subtype="PCM_16") as out, zipfile.ZipFile(directory / "chapters.zip", "w") as archive:
        for num, (ch, audio) in enumerate(zip(chapters, files), 1):
            check()
            converted = directory / "part.wav"
            media.execute([*media.ffmpeg(), "-i", audio, "-ac", "1", "-ar", "48000", "-c:a", "pcm_s16le", converted], check)
            start = out.tell()
            with sf.SoundFile(converted) as stream:
                for block in stream.blocks(blocksize=65536, dtype="int16"):
                    out.write(block)
            if num < len(files):
                out.write(np.zeros(round(pause*48000), dtype="int16"))
            timeline.extend(["[CHAPTER]", "TIMEBASE=1/48000", f"START={start}", f"END={out.tell()}", "title="+escape_meta(ch["title"])])
            archive.write(converted, f"{num:03d}.wav")
            converted.unlink()
        archive.writestr("chapters.json", json.dumps([{"track":i,"title":c["title"],"engine":c["engine"],"voice":c["voice"]} for i,c in enumerate(chapters,1)],ensure_ascii=False))
    metadata = directory / "chapter-times.txt"
    metadata.write_text("\n".join(timeline), encoding="utf8")
    media.execute([*media.ffmpeg(), "-i", wav, "-f", "ffmetadata", "-i", metadata, "-map", "0:a", "-map_metadata","1",
                   "-map_chapters","1","-c:a","aac","-b:a","96k","-movflags","+faststart","-f","mp4",directory/"book.m4b"], check, timeout=1800)
    metadata.unlink()


def production_router(submit, settings, cancel):
    router = APIRouter(prefix="/api/production/books")

    @router.get("")
    def books(req: Request):
        result = []
        root = PROJECTS / req.state.owner
        for file in root.glob("*/project.json"):
            with locked(file.parent):
                try:
                    p = recover(file.parent)
                    result.append({k:p[k] for k in ("id","name","status")})
                except HTTPException:
                    continue
        return sorted(result, key=lambda x:x["name"].casefold())

    @router.post("", status_code=201)
    def create(req: Request, draft: Book):
        key = uuid.uuid4().hex
        path = folder(req, key)
        with setup_lock("book-create-"+req.state.owner):
            if path.parent.is_dir() and sum(1 for _ in path.parent.glob("*/project.json")) >= 80:
                raise HTTPException(409, "Remove an unused narration project first.")
            path.mkdir(parents=True)
            p = {**draft.model_dump(),"id":key,"revision":1,"status":"idle","phase":"Draft","error":None,"output":None}
            write(path,p)
        return view(p,path)

    @router.get("/{key}")
    def get(key: str, req: Request):
        path = folder(req,key)
        with locked(path):
            return view(recover(path),path)

    @router.put("/{key}")
    def edit(key: str, req: Request, draft: Book):
        path = folder(req,key)
        with locked(path):
            p = recover(path)
            if p["status"]=="running" or draft.revision!=p["revision"]:
                raise HTTPException(409, "The project changed. Reopen the latest version.")
            data = draft.model_dump(exclude={"revision"})
            if any(data[k]!=p[k] for k in ("chapters","pause")):
                p["output"] = None
            p.update(**data, revision=p["revision"]+1,status="idle",phase="Saved",error=None)
            write(path,p)
            return view(p,path)

    @router.post("/{key}/render", status_code=202)
    @router.post("/{key}/render/chapter/{number}", status_code=202)
    def render(key: str, req: Request, number: int | None = None, revision: int | None = None):
        path=folder(req,key)
        with locked(path):
            p = recover(path)
            if p["status"]=="running":
                raise HTTPException(409,"This project is rendering.")
            if revision is not None and revision != p["revision"]:
                raise HTTPException(409, "The project changed. Reopen the latest version.")
            if number is not None and not 1 <= number <= len(p["chapters"]):
                raise HTTPException(404, "Chapter not found.")
            chapters = list(enumerate(p["chapters"], 1))
            if number is not None:
                chapters = [chapters[number - 1]]
            if any(not chapter["text"].strip() for _, chapter in chapters):
                raise HTTPException(422,"Enter a script for each chapter.")
            if not jobs.acquire(False):
                raise HTTPException(429,"The production queue is full. Try again shortly.")
            holder=lease(path)
            if not holder:
                jobs.release()
                raise HTTPException(409,"The project's previous job is finishing.")
            op=Operation(path)
            def run():
                try:
                    files=[]; cache=path/"cache"; cache.mkdir(exist_ok=True)
                    with tempfile.TemporaryDirectory(dir=path) as tmp:
                        work=Path(tmp)
                        for i,ch in chapters:
                            op.check()
                            if shutil.disk_usage(path).free < 1024**3:
                                raise RuntimeError("The studio needs at least 1 GiB of free space for export.")
                            fields=synthesis_fields(ch)
                            f=cache/(chapter_key(ch)+".wav")
                            if not f.is_file():
                                job=submit(req,settings(**fields, device="auto"),directory=work)
                                try:
                                    while not job.done.wait(.3):
                                        op.stage(f"Chapter {i}/{len(p['chapters'])} · {job.current_phase()}")
                                except Interrupted:
                                    cancel(job)
                                    job.done.wait()
                                    raise
                                if not job.take:
                                    raise RuntimeError(job.error or "Chapter render cancelled.")
                                free_space(path.parent, kind="narration", limit=8 * 1024**3)
                                (work/(job.id+".wav")).replace(f)
                            files.append(f)
                        if number is not None:
                            op.check()
                            p.update(phase=f"Chapter {number} ready",status="idle",error=None)
                        else:
                            op.stage("Assembling the audiobook")
                            with setup_lock("book-assemble-"+req.state.owner):
                                op.check()
                                assemble(p["chapters"],files,p["pause"],work/"export",op.check,path.parent)
                            op.check()
                            version=uuid.uuid4().hex
                            (work/"export").replace(path/version)
                            p.update(output=version,phase="Audiobook ready",status="idle",error=None)
                except Interrupted:
                    p.update(status="idle",phase="Cancelled",error=None)
                except Exception as exc:
                    logging.exception("Narration render failed")
                    error=exc.detail if isinstance(exc,HTTPException) else str(exc) if isinstance(exc,(ValueError,RuntimeError)) else "See the studio host log."
                    p.update(status="failed",phase="Render failed",error=str(error)[:400])
                finally:
                    try:
                        with locked(path):
                            p["revision"]+=1
                            write(path,p)
                            view(p,path, {i for i,_ in chapters} if p["status"]=="idle" and not p["error"] and p["phase"]!="Cancelled" else ())
                            if p["phase"] == "Audiobook ready":
                                for old in path.iterdir():
                                    if old.is_dir() and re.fullmatch("[0-9a-f]{32}",old.name) and old.name!=p["output"]:
                                        shutil.rmtree(old,ignore_errors=True)
                            if p["status"] == "idle" and not p["error"]:
                                used = {chapter_key(ch) for ch in p["chapters"]}
                                for old in cache.glob("*.wav"):
                                    if old.stem not in used:
                                        old.unlink(missing_ok=True)
                    finally:
                        with running_guard:
                            running.pop(path, None)
                        holder.close()
                        jobs.release()
            try:
                op.cancel.unlink(missing_ok=True)
                op.stage("Waiting for the studio")
                p.update(status="running",phase="Waiting for the studio",error=None)
                write(path,p)
                result=view(p,path)
                thread = threading.Thread(target=run,daemon=True,name="narration-render")
                with running_guard:
                    if sum(other.parent == path.parent for other in running) >= 2:
                        raise HTTPException(429, "Two of your narration projects are already running.")
                    running[path] = thread
                    thread.start()
                return result
            except Exception:
                with running_guard:
                    running.pop(path, None)
                p.update(status="idle", phase="Ready to render")
                write(path, p)
                holder.close(); jobs.release()
                raise

    @router.post("/{key}/cancel")
    def stop(key:str,req:Request):
        path=folder(req,key)
        with locked(path):
            p=recover(path)
            if p["status"]=="running":
                (path/".cancel").touch()
            return view(p,path)

    @router.get("/{key}/audio/{digest}")
    def chapter_audio(key: str, digest: str, req: Request):
        path = folder(req, key)
        project = read(path)
        if not any(chapter_key(ch) == digest for ch in project["chapters"]):
            raise HTTPException(404, "Chapter recording not found.")
        audio = path / "cache" / (digest + ".wav")
        if not audio.is_file():
            raise HTTPException(404, "Generate this chapter to hear it.")
        return FileResponse(audio, media_type="audio/wav")

    @router.get("/{key}/export/{kind}")
    def download(key:str,kind:str,req:Request):
        path=folder(req,key)
        p=read(path)
        names={"wav":("book.wav","audio/wav"),"m4b":("book.m4b","audio/mp4"),"zip":("chapters.zip","application/zip")}
        if not p.get("output") or kind not in names:
            raise HTTPException(404,"Render this project to create its exports.")
        name,mime=names[kind]
        return FileResponse(path/p["output"]/name,media_type=mime,filename=p["name"]+"."+kind)

    @router.delete("/{key}")
    def delete(key:str,req:Request):
        path=folder(req,key)
        with locked(path):
            if recover(path)["status"]=="running":
                raise HTTPException(409,"Cancel the render before deleting this project.")
            try:
                shutil.rmtree(path)
            except PermissionError:
                raise HTTPException(409,"Close the audio preview and try again.")
        return {"deleted":key}

    return router

