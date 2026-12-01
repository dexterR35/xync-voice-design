import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

import recording_library as library


class RecordingLibraryTests(unittest.TestCase):
    def test_paged_private_catalog_and_reversible_removal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "takes" / "private"
            home = root / "owner"
            home.mkdir(parents=True)
            media = home / "clip.wav"
            sf.write(media,np.sin(np.arange(8000)*.1),8000)
            with library.database(home) as db:
                for n in range(2100):
                    record = {"id":str(n),"text":f"Line {n}.","created":1,"seed":n,"engine":"fish"}
                    library.insert(db,"studio",record,media)
            app = FastAPI()

            @app.middleware("http")
            async def session(req: Request, call):
                req.state.local = False
                req.state.owner = req.headers.get("owner","owner")
                return await call(req)

            app.include_router(library.catalog_router(lambda req: root / req.state.owner))
            with TestClient(app) as client:
                page = client.get("/api/library?kind=studio").json()
                self.assertEqual(len(page["items"]),24)
                following = client.get("/api/library",params={"kind":"studio","cursor":page["next"]}).json()
                self.assertTrue({i["id"] for i in page["items"]}.isdisjoint(i["id"] for i in following["items"]))
                url = "/api/library/1999"
                self.assertEqual(client.get(url).json()["seed"],1999)
                self.assertEqual(client.get(url+"/waveform").json()["duration"],1)
                self.assertEqual(client.post(url+"/trash",headers={"owner":"guest"}).status_code,404)
                self.assertEqual(client.post(url+"/trash").status_code,200)
                self.assertEqual(client.get("/api/library?kind=studio&q=1999").json()["items"],[])
                self.assertEqual(client.get("/api/library?kind=studio&trash=true").json()["items"][0]["id"],"1999")
                self.assertEqual(client.post(url+"/restore").status_code,200)
                self.assertEqual(client.get("/api/library?kind=studio&q=1999").json()["items"][0]["id"],"1999")
                self.assertEqual(client.get(url+"/audio").content,media.read_bytes())
                self.assertEqual(client.post(url+"/purge").status_code,409)
                # Remove a separate recording to exercise physical deletion.
                temp_audio=home/"disposable.wav"
                temp_audio.write_bytes(media.read_bytes())
                library.index_take(home,"studio",{"id":"disposable","text":"Delete this"},temp_audio)
                client.post("/api/library/disposable/trash")
                self.assertEqual(client.post("/api/library/disposable/purge").status_code,200)
                self.assertFalse(temp_audio.exists())
                self.assertEqual(client.get("/api/library/disposable/audio").status_code,404)

    def test_project_recording_survives_project_audio_replacement(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "production-projects" / "owner" / "book"
            project.mkdir(parents=True)
            audio = project / "book.wav"
            sf.write(audio,np.ones(8000)*.25,8000)
            key = library.project_record(project,"master",audio,{"title":"First version"})
            home = library.project_home(project)
            original = audio.read_bytes()
            audio.unlink()
            with library.database(home) as db:
                row = db.execute("SELECT * FROM recordings WHERE id=?",(key,)).fetchone()
                self.assertEqual(Path(row["file"]).read_bytes(),original)
                self.assertEqual(json.loads(row["metadata"])["title"],"First version")

