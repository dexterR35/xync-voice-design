"""Private narration state and alignment of real chapter markers with the PCM master."""
import json
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import numpy as np
import soundfile as sf
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

import production


class NarrationTests(unittest.TestCase):
    def test_revisions_and_private_drafts(self):
        app = FastAPI()
        @app.middleware("http")
        async def owner(req: Request, next_call):
            req.state.owner = req.headers.get("test-owner", "a")
            return await next_call(req)
        app.include_router(production.production_router(None, None, None))
        with tempfile.TemporaryDirectory() as temp, patch.object(production, "PROJECTS", Path(temp)), TestClient(app) as client:
            route = "/api/production/books"
            body = {"chapters":[{"title":"A chapter","text":"Some dialogue."}]}
            created = client.post(route, json=body)
            self.assertEqual(created.status_code, 201)
            url = route + "/" + created.json()["id"]
            self.assertEqual(client.get(url, headers={"test-owner":"b"}).status_code, 404)
            self.assertEqual(client.get(route, headers={"test-owner":"b"}).json(), [])
            self.assertEqual(client.put(url, json={**body,"revision":1}).status_code, 200)
            self.assertEqual(client.put(url, json={**body,"revision":1}).status_code, 409)
            self.assertEqual(client.get(url+"/export/m4b").status_code, 404)
            self.assertEqual(client.delete(url).status_code, 200)

    def test_generate_one_chapter_and_reopen_its_private_audio(self):
        app = FastAPI()

        @app.middleware("http")
        async def owner(req: Request, next_call):
            req.state.owner = req.headers.get("test-owner", "a")
            return await next_call(req)

        def submit(req, fields, directory):
            sf.write(directory / "sample.wav", np.zeros(8000), 16000)
            done = threading.Event()
            done.set()
            return SimpleNamespace(id="sample", done=done, take=True)

        app.include_router(production.production_router(submit, dict, None))
        with tempfile.TemporaryDirectory() as temp, patch.object(production, "PROJECTS", Path(temp)), TestClient(app) as client:
            route = "/api/production/books"
            chapters = [{"title":"Opening","text":"Welcome."}, {"title":"Next","text":""}]
            project = client.post(route, json={"chapters":chapters}).json()
            url = route + "/" + project["id"]
            self.assertEqual(client.post(url+"/render/chapter/3").status_code, 404)
            self.assertEqual(client.post(url+"/render/chapter/1?revision=0").status_code, 409)
            self.assertEqual(client.post(url+"/render/chapter/1").status_code, 202)
            for _ in range(100):
                project = client.get(url).json()
                if project["status"] != "running":
                    break
                time.sleep(.02)
            self.assertEqual(project["phase"], "Chapter 1 ready")
            self.assertFalse(project["downloads"])
            recording, = project["recordings"]
            self.assertEqual(recording["duration"], .5)
            self.assertEqual(client.get(recording["url"]).content[:4], b"RIFF")
            self.assertEqual(client.get(recording["url"], headers={"test-owner":"b"}).status_code, 404)
            chapters.reverse()
            chapters[1]["title"] = "Renamed"
            project = client.put(url,json={"chapters":chapters,"revision":project["revision"]}).json()
            self.assertEqual(project["recordings"][0]["chapter"], 2)
            self.assertEqual(project["recordings"][0]["url"], recording["url"])
            chapters[1]["text"] = "A new script."
            project = client.put(url,json={"chapters":chapters,"revision":project["revision"]}).json()
            self.assertFalse(project["recordings"])
            self.assertEqual(client.get(recording["url"]).status_code, 404)

    def test_export_preserves_titles_track_order_and_duration(self):
        import subprocess
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "test.wav"
            sf.write(source, np.zeros(8000), 16000)
            chapters = [{"title":s, "engine":"kokoro", "voice":"af_heart"} for s in ("One; #1", "Două = Two")]
            destination = root / "export"
            production.assemble(chapters, [source,source], .25, destination, lambda:None)
            self.assertAlmostEqual(sf.info(destination/"book.wav").duration, 1.25, places=3)
            with zipfile.ZipFile(destination/"chapters.zip") as archive:
                self.assertEqual(archive.namelist(), ["001.wav","002.wav","chapters.json"])
            probe = production.media.tool("ffprobe")
            data = subprocess.check_output([probe,"-v","error","-of","json","-show_chapters",destination/"book.m4b"])
            stamps = json.loads(data)["chapters"]
            self.assertEqual([c["tags"]["title"] for c in stamps], [c["title"] for c in chapters])
            self.assertAlmostEqual(float(stamps[1]["start_time"]),.75,places=2)

