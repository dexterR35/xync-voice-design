import hashlib
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import numpy as np
import soundfile as sf

import server
from test_studio import Browser, studio
from voice_catalog import native_voices, references, starter_voices


class VoiceDesignTests(unittest.TestCase):
    def test_catalog_points_to_distinct_recordings_with_reference_transcripts(self):
        voices = list(native_voices())
        self.assertEqual(len(voices), 54)
        self.assertEqual(len({v["id"] for v in voices}), 54)
        refs = list(references("fish"))
        self.assertGreaterEqual(len(list(starter_voices())), 18)
        self.assertEqual(len(refs), len(voices) + len(list(starter_voices())))
        hashes = set()
        for item in refs:
            self.assertTrue(item["transcript"])
            path = Path(item["path"])
            self.assertGreater(sf.info(path).duration, 5)
            hashes.add(hashlib.sha256(path.read_bytes()).digest())
        self.assertEqual(len(hashes), len(refs))

    def test_reference_render_uses_chosen_language_and_recording(self):
        stages = []

        def render(command, cwd, log, job, timeout, *args, **kwargs):
            worker = Path(command[1]).name
            if worker == "studio_setup.py":
                return 0
            payload = json.loads(Path(command[-1]).read_text(encoding="utf8"))
            stages.append((worker, payload))
            sf.write(payload["output"], np.zeros(24000, dtype=np.float32), 24000)
            return 0

        with studio() as url, patch.object(server, "run_child", side_effect=render):
            owner = Browser(url)
            self.assertEqual(owner.submit(engine="turbo", speech_language="fr")[0], 422)
            status, job = owner.submit(engine="kokoro", voice="designed-lantern", speech_language="es", device="cpu")
            self.assertEqual(status, 202)
            self.assertEqual(owner.wait(job["id"])["status"], "completed")
        self.assertEqual([stage for stage, _ in stages], ["run.py", "reference_worker.py"])
        speech, conversion = (payload for _, payload in stages)
        self.assertEqual(speech["speech_language"], "es")
        self.assertTrue(speech["base_voice"].startswith("ef_"))
        self.assertEqual(speech["output"], conversion["source_audio"])
        self.assertEqual(Path(conversion["voice_path"]).name, "lantern.wav")

    def test_saved_design_is_only_offered_to_chosen_models(self):
        def render(command, cwd, log, job, timeout, *args, **kwargs):
            if "studio_setup.py" in str(command[1]):
                return 0
            payload = json.loads(Path(command[-1]).read_text(encoding="utf8"))
            sf.write(payload["output"], np.zeros(24000 * 6, dtype=np.float32), 24000)
            return 0

        def offered(owner, key):
            return {engine for engine in ("chatterbox", "turbo", "kokoro", "f5", "fish")
                    if any(v["id"] == key for v in owner.call("GET", "/api/voices?engine=" + engine)[1])}

        with studio() as url, patch.object(server, "run_child", side_effect=render):
            owner = Browser(url)
            key = owner.submit(engine="design", text="Listen for the train.", direction="A steady narrator.")[1]["id"]
            self.assertEqual(owner.wait(key)["status"], "completed")
            save = "/api/design/auditions/" + key + "/save"
            self.assertEqual(owner.call("POST", save, {"name": "N", "transcript": "Listen.", "engines": []})[0], 422)
            self.assertEqual(owner.call("POST", save, {"name": "N", "transcript": "Listen.", "engines": ["design"]})[0], 422)
            self.assertEqual(owner.call("POST", save, {"name": "N", "transcript": "Listen.", "engines": ["fish", "f5"]})[0], 200)
            self.assertEqual(offered(owner, key), {"f5", "fish"})
            profile = next(v for v in owner.call("GET", "/api/design/voices")[1] if v["id"] == key)
            self.assertEqual(profile["engines"], ["f5", "fish"])
            self.assertEqual(owner.submit(engine="chatterbox", voice=key)[0], 400)
            self.assertEqual(owner.call("PUT", "/api/design/voices/" + key + "/engines", {"engines": ["chatterbox"]})[0], 200)
            self.assertEqual(offered(owner, key), {"chatterbox"})
            # Auditions stay on the Voice design page; the studio list can exclude them.
            kinds = {item["kind"] for item in owner.call("GET", "/api/library?exclude=design")[1]["items"]}
            self.assertNotIn("design", kinds)

    def test_saved_design_stays_private_and_carries_transcript(self):
        def render(command, cwd, log, job, timeout, *args, **kwargs):
            if "studio_setup.py" in str(command[1]):
                return 0
            payload = json.loads(Path(command[-1]).read_text(encoding="utf8"))
            sf.write(payload["output"], np.zeros(24000 * 6, dtype=np.float32), 24000)
            return 0

        with studio() as url, patch.object(server, "run_child", side_effect=render):
            owner, guest = Browser(url), Browser(url)
            status, job = owner.submit(engine="design", text="Listen for the train.", direction="A steady narrator.")
            self.assertEqual(status, 202)
            key = job["id"]
            self.assertEqual(owner.wait(key)["status"], "completed")
            endpoint = "/api/design/auditions/" + key
            self.assertEqual(guest.call("GET", endpoint + "/audio")[0], 404)
            self.assertEqual(owner.call("GET", "/api/history")[1], [])
            self.assertEqual(owner.call("POST", endpoint + "/save", {"name": "Narrator", "transcript": "Listen for the train."})[0], 200)
            for engine in ("kokoro", "chatterbox", "turbo", "f5", "fish"):
                items = owner.call("GET", "/api/voices?engine=" + engine)[1]
                self.assertEqual({v["id"] for v in items if v["id"].startswith("designed-") and v["uses_reference"]},
                                 {"designed-" + v["id"] for v in starter_voices()})
                self.assertEqual(next(v for v in items if v["id"] == key)["transcript"], "Listen for the train.")
            self.assertEqual(guest.call("GET", "/api/voices/" + key)[0], 404)
            self.assertEqual(owner.call("DELETE", endpoint)[0], 200)
            self.assertEqual(owner.call("GET", "/api/voices/" + key)[0], 200)
            self.assertEqual(owner.call("DELETE", "/api/voices/" + key)[0], 200)
