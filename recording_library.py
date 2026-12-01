"""Per-workspace recording catalog. WAV files remain streamable and seekable on disk."""
import hashlib
import json
import os
import shutil
import sqlite3
import threading
from contextlib import closing, contextmanager
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse

_initialized = set()
_guard = threading.RLock()
# Keep previously saved audio browsable after its generator is uninstalled.
TAKE_KINDS = {"studio", "design", "sfx", "music", "voxcpm2", "zonos3-mini"}


@contextmanager
def database(home):
    folder = home / "library"
    folder.mkdir(parents=True, exist_ok=True)
    file = folder / "recordings.sqlite3"
    with closing(sqlite3.connect(file, timeout=30)) as db, db:
        db.row_factory = sqlite3.Row
        with _guard:
            if file not in _initialized:
                db.executescript("""
                    CREATE TABLE IF NOT EXISTS recordings (
                        seq INTEGER PRIMARY KEY, id TEXT UNIQUE NOT NULL, kind TEXT NOT NULL,
                        created REAL NOT NULL, engine TEXT, text TEXT, metadata TEXT NOT NULL,
                        file TEXT NOT NULL, local_only INTEGER NOT NULL DEFAULT 0,
                        trashed INTEGER NOT NULL DEFAULT 0);
                    CREATE INDEX IF NOT EXISTS browse ON recordings(trashed, created DESC, seq DESC);
                    CREATE TABLE IF NOT EXISTS envelopes (id TEXT PRIMARY KEY, data TEXT NOT NULL);
                    CREATE TABLE IF NOT EXISTS migrations (name TEXT PRIMARY KEY);
                """)
                _initialized.add(file)
        yield db


def insert(db, kind, record, audio, local=False):
    db.execute("""INSERT OR IGNORE INTO recordings
        (id,kind,created,engine,text,metadata,file,local_only) VALUES(?,?,?,?,?,?,?,?)""",
        (record["id"], kind, record.get("created", 0), record.get("engine", "chatterbox"),
         " ".join(str(record.get(k) or "") for k in ("title","text","voice_name","direction","engine")),
         json.dumps(record,ensure_ascii=False), str(audio), int(local)))


def index_take(home, kind, record, audio):
    with database(home) as db:
        insert(db, kind, record, audio)


def migrate(home, local):
    with database(home) as db:
        locations = [("takes",home,"studio"), ("auditions",home/"design","design"),
                     ("host",home.parent.parent if local else None,"studio")]
        locations.extend((kind, home/kind, kind) for kind in sorted(TAKE_KINDS - {"studio","design"}))
        for name, folder, kind in locations:
            if folder is None or db.execute("SELECT 1 FROM migrations WHERE name=?", (name,)).fetchone():
                continue
            for file in folder.glob("*.json"):
                try:
                    record = json.loads(file.read_text(encoding="utf8"))
                    if record.get("id") == file.stem and file.with_suffix(".wav").is_file():
                        insert(db, kind, record, file.with_suffix(".wav"), name == "host")
                except (OSError, ValueError, AttributeError):
                    continue
            db.execute("INSERT OR IGNORE INTO migrations VALUES(?)",(name,))


def project_home(path):
    projects = path.parents[1]
    base = projects.parent if projects.name in ("production-projects", "dubbing-projects") else projects
    return base / "takes" / "private" / path.parent.name


def project_record(path, kind, audio, metadata, *, regenerate=False):
    """Keep immutable render audio available after a project is edited or removed."""
    home = project_home(path)
    key = hashlib.sha256((kind + "/" + str(audio.relative_to(path.parent))).encode()).hexdigest()
    with database(home) as db:
        db.execute("BEGIN IMMEDIATE")
        found = db.execute("SELECT trashed FROM recordings WHERE id=?", (key,)).fetchone()
        if found:
            if not regenerate or not found["trashed"]:
                return None if found["trashed"] else key
            db.execute("DELETE FROM recordings WHERE id=?",(key,))
        target = home / "library" / (key + ".wav")
        if not target.exists():
            try:
                os.link(audio,target)
            except OSError:
                pending = target.with_suffix(".partial")
                shutil.copyfile(audio,pending)
                pending.replace(target)
        insert(db,kind,dict(metadata,id=key,project=path.name,created=audio.stat().st_mtime),target)
        return key


def migrate_projects(home):
    # Project outputs generated before the catalog existed may never have been reopened.
    import production
    import dubbing
    with database(home) as db:
        if db.execute("SELECT 1 FROM migrations WHERE name='projects'").fetchone():
            return
    for module in (production,dubbing):
        for file in (module.PROJECTS / home.name).glob("*/project.json"):
            with dubbing.locked(file.parent):
                try:
                    module.view(dubbing.read(file.parent),file.parent)
                except (OSError, ValueError, KeyError, HTTPException):
                    continue
    with database(home) as db:
        db.execute("INSERT OR IGNORE INTO migrations VALUES('projects')")


def recording(home, key, local):
    """A playable catalogued recording: its metadata, kind and audio path."""
    with database(home) as db:
        row = db.execute("SELECT kind,metadata,file FROM recordings WHERE id=? AND trashed=0 AND local_only<=?",
                         (key, int(local))).fetchone()
    if row is None or not Path(row["file"]).is_file():
        raise HTTPException(404, "Recording unavailable.")
    return json.loads(row["metadata"]), row["kind"], Path(row["file"])


def catalog_router(home_for):
    router = APIRouter(prefix="/api/library")

    def lookup(db, req, key):
        row = db.execute("SELECT * FROM recordings WHERE id=? AND trashed<2 AND local_only<=?",(key,int(req.state.local))).fetchone()
        if row is None:
            raise HTTPException(404,"Recording unavailable.")
        return row

    @router.get("")
    def library(req: Request, kind: str = "", trash: bool = False, engine: str = "", exclude: str = "",
                q: str = Query("",max_length=200), cursor: int = 0, limit: int = Query(24,ge=1,le=80)):
        home = home_for(req)
        migrate(home, req.state.local)
        if kind not in TAKE_KINDS:
            migrate_projects(home)
        clauses = ["trashed=?", "local_only<=?"]
        args = [int(trash), int(req.state.local)]
        if kind:
            clauses.append("kind=?")
            args.append(kind)
        for hidden in filter(None, exclude.split(",")[:8]):
            clauses.append("kind<>?")
            args.append(hidden)
        if engine:
            clauses.append("engine=?")
            args.append(engine)
        if q.strip():
            clauses.append("instr(lower(text),lower(?))>0")
            args.append(q.strip())
        with database(home) as db:
            if cursor:
                boundary = db.execute("SELECT created,seq FROM recordings WHERE seq=?", (cursor,)).fetchone()
                if boundary:
                    clauses.append("(created,seq)<(?,?)")
                    args.extend(boundary)
            rows = db.execute("SELECT seq,metadata,kind FROM recordings WHERE " + " AND ".join(clauses)
                              + " ORDER BY created DESC,seq DESC LIMIT ?", (*args,limit+1)).fetchall()
            items = []
            for row in rows[:limit]:
                item = json.loads(row["metadata"])
                summary = {k:item[k] for k in ("id","engine","title","created","duration","voice","voice_name","language","seed","target","direction","enhanced","enhanced_from") if k in item}
                summary["text"] = item.get("text","")[:160]
                if len(item.get("text","")) > 160:
                    summary["text"] = summary["text"].rstrip()+"…"
                items.append(dict(summary,kind=row["kind"]))
            return {"items":items,
                    "next":rows[limit-1]["seq"] if len(rows)>limit else None}

    @router.post("/{key}/{operation}")
    def change(req: Request, key: str, operation: str):
        if operation not in ("trash","restore","purge"):
            raise HTTPException(404,"Unknown action.")
        home = home_for(req)
        migrate(home,req.state.local)
        with database(home) as db:
            db.execute("BEGIN IMMEDIATE")
            row = lookup(db,req,key)
            if operation=="purge":
                if row["trashed"]!=1:
                    raise HTTPException(409,"Move this recording to Trash first.")
                file = Path(row["file"])
                if not row["local_only"] and file.is_relative_to(home):
                    try:
                        file.unlink(missing_ok=True)
                        if row["kind"] in TAKE_KINDS:
                            file.with_suffix(".json").unlink(missing_ok=True)
                    except PermissionError:
                        raise HTTPException(409,"Stop playback before deleting the recording.")
                db.execute("DELETE FROM envelopes WHERE id=?",(key,))
                db.execute("UPDATE recordings SET trashed=2, metadata='{}', text='' WHERE id=?",(key,))
                return {"id":key,"purged":True}
            db.execute("UPDATE recordings SET trashed=? WHERE id=?",(int(operation=="trash"),key))
        return {"id":key,"trashed":operation=="trash"}

    @router.get("/{key}")
    def details(req: Request, key: str):
        with database(home_for(req)) as db:
            row = lookup(db,req,key)
            return dict(json.loads(row["metadata"]),kind=row["kind"])

    @router.get("/{key}/waveform")
    def waveform(req: Request, key: str):
        import numpy as np
        import soundfile as sf
        home = home_for(req)
        with database(home) as db:
            row = lookup(db,req,key)
            cached = db.execute("SELECT data FROM envelopes WHERE id=?",(key,)).fetchone()
            if cached:
                return json.loads(cached["data"])
        try:
            with sf.SoundFile(row["file"]) as source:
                peaks = np.zeros(1024,dtype=np.float32)
                duration = source.frames / source.samplerate
                if source.frames:
                    offset = 0
                    for block in source.blocks(blocksize=65536,dtype="float32",always_2d=True):
                        bins = np.arange(offset,offset+len(block),dtype=np.int64)*1024//source.frames
                        starts = np.r_[0, np.flatnonzero(np.diff(bins))+1]
                        amplitudes = np.maximum.reduceat(np.abs(block).max(axis=1),starts)
                        peaks[bins[starts]] = np.maximum(peaks[bins[starts]],amplitudes)
                        offset += len(block)
                data = {"duration":duration,"peaks":(peaks/max(.01,float(peaks.max()))).round(3).tolist()}
        except (OSError,RuntimeError):
            raise HTTPException(404,"Audio file unavailable.")
        with database(home) as db:
            db.execute("INSERT OR IGNORE INTO envelopes VALUES(?,?)",(key,json.dumps(data)))
        return data

    @router.get("/{key}/audio")
    def stream(req: Request,key: str):
        with database(home_for(req)) as db:
            row = lookup(db,req,key)
            if not Path(row["file"]).is_file():
                raise HTTPException(404,"Audio file missing.")
            return FileResponse(row["file"],media_type="audio/wav")
    return router


def legacy_list(home, local, kind):
    migrate(home,local)
    with database(home) as db:
        return [json.loads(row[0]) for row in db.execute(
            "SELECT metadata FROM recordings WHERE kind=? AND trashed=0 AND local_only<=? ORDER BY created DESC",
            (kind,int(local)))]


def discard(home, local, key, kind):
    migrate(home,local)
    with database(home) as db:
        updated = db.execute("UPDATE recordings SET trashed=1 WHERE id=? AND kind=? AND trashed<2 AND local_only<=?",
                             (key,kind,int(local)))
        if not updated.rowcount:
            raise HTTPException(404,"Recording unavailable.")
    return {"deleted":key}
