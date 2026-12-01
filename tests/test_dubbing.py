"""Editing, cancellation and recovery with private project storage."""
import tempfile
import json
import time
import unittest
import io
import shutil
from pathlib import Path
from unittest.mock import patch
import numpy as np
import soundfile as sf
from urllib.error import HTTPError

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

import dubbing
import dubbing_argos
import dubbing_translate


class DubbingProjects(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.enterContext(patch.object(dubbing, "PROJECTS", Path(self.tmp.name)))
        app = FastAPI()

        @app.middleware("http")
        async def browser(req: Request, call_next):
            req.state.owner = req.headers.get("test-owner", "a")
            return await call_next(req)

        app.include_router(dubbing.dubbing_router(None, None, None))
        self.client = self.enterContext(TestClient(app))
        with patch.object(dubbing.media, "import_media", return_value=(5.0, "")):
            reply = self.client.post("/api/dubbing/projects", files={"file":("source.wav", b"fixture", "audio/wav")},
                                     data={"targets":"en,es", "source_language":"en", "speakers":"2"})
        self.assertEqual(reply.status_code, 201, reply.text)
        self.project = reply.json()
        self.url = "/api/dubbing/projects/" + self.project["id"]
        self.path = dubbing.PROJECTS/"a"/self.project["id"]

    def test_private_source_and_optimistic_edits(self):
        self.assertEqual(self.client.get(self.url+"/source", headers={"test-owner":"b"}).status_code, 404)
        self.assertEqual(self.client.get("/api/dubbing/projects", headers={"test-owner":"b"}).json(), [])
        data = {"revision":1, "segments":[{"id":"intro", "speaker":"sp1", "start":.02, "end":1.5, "text":"Hello."}]}
        reply = self.client.put(self.url, json=data)
        self.assertEqual(reply.status_code, 200, reply.text)
        self.assertEqual(self.client.put(self.url, json=data).status_code, 409)
        self.assertIn("00:00:00,020 --> 00:00:01,500", self.client.get(self.url+"/transcript.srt").text)
        self.assertEqual(self.client.put(self.url, json={"revision":2,"segments":[dict(data["segments"][0],end=9)]}).status_code, 422)

    def test_cancel_and_resume_after_interruption(self):
        def hold(op, *_):
            while True:
                op.check()
                time.sleep(.01)

        with patch.object(dubbing, "transcribe", hold):
            self.assertEqual(self.client.post(self.url+"/transcribe").status_code, 202)
            self.assertEqual(self.client.post(self.url+"/transcribe").status_code, 409)
            self.assertEqual(self.client.delete(self.url).status_code, 409)
            self.client.post(self.url+"/cancel")
            deadline = time.monotonic()+5
            while time.monotonic() < deadline:
                current = self.client.get(self.url).json()
                if current["status"] == "idle":
                    break
                time.sleep(.02)
            self.assertEqual(current["phase"], "Cancelled")
        state = dubbing.read(self.path)
        state["status"] = "running"
        dubbing.write(self.path, state)
        recovered = self.client.get(self.url).json()
        self.assertEqual(recovered["phase"], "Interrupted")
        self.assertEqual(self.client.delete(self.url).status_code, 200)

    def test_edit_keeps_unaffected_target_export(self):
        state = dubbing.read(self.path)
        state["segments"] = [dict(id="s1", start=0., end=2., speaker="sp1", text="One.", translations={"es":"Uno.","en":"One."})]
        state["outputs"] = {"es":"a"*32, "en":"b"*32}
        dubbing.write(self.path, state)
        state["segments"][0]["translations"]["es"] = "Primero."
        result = self.client.put(self.url, json={"segments":state["segments"], "revision":1})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(set(result.json()["exports"]), {"en"})

    def test_translator_selection_and_language_routes(self):
        self.assertEqual(self.project["translator"], "qwen")
        edited = self.client.put(self.url, json={"revision":1, "translator":"argos"})
        self.assertEqual(edited.status_code, 200, edited.text)
        self.assertEqual(edited.json()["translator"], "argos")
        self.assertEqual(self.client.put(self.url, json={"revision":2,"translator":"remote"}).status_code, 422)
        packages = {("ro","en"):"ro-en", ("en","es"):"en-es"}
        self.assertEqual(dubbing_argos.route("ro","es",packages), ["ro-en","en-es"])
        self.assertEqual(dubbing_argos.route("en","es",packages), ["en-es"])
        with self.assertRaisesRegex(ValueError, "Choose Qwen"):
            dubbing_argos.route("ro","zz",packages)

    def test_qwen_retries_cuda_error_on_cpu(self):
        from copy import deepcopy
        calls = []
        def api(_, payload, timeout):
            calls.append(deepcopy(payload))
            if len(calls) == 1:
                raise HTTPError("local", 500, "failure", {}, io.BytesIO(b"CUDA out of memory"))
            return {"message":{"content":'{"translations":["Hola"]}'}}
        spec = {"source":"en","target":"es","tone":"","progress":str(self.path/".progress")}
        with patch.object(dubbing_translate.local_assistant, "api", api):
            result = dubbing_translate.translate([{"speaker":"sp1","text":"Hello","seconds":1}], spec)
        self.assertEqual(result, ["Hola"])
        self.assertNotIn("num_gpu",calls[0]["options"])
        self.assertEqual(calls[1]["options"]["num_gpu"], 0)

    def test_batch_resumes_after_later_target_fails(self):
        state = dubbing.read(self.path)
        state["segments"] = [dict(id="s1",start=0.,end=2.,speaker="sp1",text="One.",translations={"en":"One.","es":"Uno."})]
        dubbing.write(self.path, state)
        attempts = []
        def fake_render(op, p, temp, target, *_):
            attempts.append(target)
            if attempts == ["en", "es"]:
                raise ValueError("The second target was interrupted")
            p["outputs"][target] = "a"*32
        def batch():
            self.assertEqual(self.client.post(self.url+"/dub-all").status_code, 202)
            for _ in range(200):
                project = self.client.get(self.url).json()
                if project["status"] != "running":
                    return project
                time.sleep(.01)
            self.fail("Batch did not complete.")
        with patch.object(dubbing, "render_track", fake_render):
            with self.assertLogs(level="ERROR"):
                first = batch()
            self.assertEqual(set(first["exports"]), {"en"})
            self.assertEqual(first["status"], "failed")
            final = batch()
        self.assertEqual(attempts, ["en","es","es"])
        self.assertEqual(final["status"], "idle")
        self.assertEqual(set(final["exports"]), {"es","en"})

    @unittest.skipUnless(shutil.which("ffmpeg"), "local FFmpeg required")
    def test_private_music_and_effects_replacement(self):
        buffer = io.BytesIO()
        sf.write(buffer, np.zeros(4800, dtype="float32"), 48000, format="WAV")
        result = self.client.post(self.url+"/bed", files={"file":("effects.wav",buffer.getvalue(),"audio/wav")})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertTrue(result.json()["has_bed"])
        self.assertEqual(result.json()["bed_name"],"effects.wav")
        self.assertEqual(self.client.get(self.url+"/bed", headers={"test-owner":"b"}).status_code,404)
        self.assertTrue(self.client.get(self.url+"/bed").content.startswith(b"fLaC"))
        self.assertFalse(self.client.delete(self.url+"/bed").json()["has_bed"])
        self.assertEqual(self.client.get(self.url+"/bed").status_code, 404)

    @unittest.skipUnless(shutil.which("ffmpeg"), "local FFmpeg required")
    def test_voiceover_preserves_longer_track(self):
        media = dubbing.media
        folder = Path(self.tmp.name)
        video = folder / "silent.mp4"
        wav = folder / "narration.wav"
        media.execute([*media.ffmpeg(), "-f", "lavfi", "-i", "color=s=32x32:r=25:d=1",
                       "-c:v", "libx264", video])
        for seconds in (.5, 1.6):
            with self.subTest(narration_seconds=seconds):
                sf.write(wav, np.zeros(round(24000*seconds), dtype="float32"), 24000)
                output = folder / "narrated.mp4"
                media.narrate_video(video, wav, output)
                streams = json.loads(media.execute([media.tool("ffprobe"), "-v", "error",
                    "-show_entries", "stream=codec_type,duration", "-of", "json", output]))["streams"]
                self.assertEqual({s["codec_type"] for s in streams}, {"audio", "video"})
                for stream in streams:
                    self.assertAlmostEqual(float(stream["duration"]), max(seconds, 1), delta=.05)
