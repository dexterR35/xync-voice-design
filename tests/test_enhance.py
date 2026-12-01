import json
from pathlib import Path
import unittest
from unittest.mock import patch

import numpy as np
import soundfile as sf

import server
from test_studio import Browser, studio


def fake_worker(stages):
    def render(command, cwd, log, job, timeout, *args, **kwargs):
        if Path(command[1]).name == "studio_setup.py":
            stages.append(("setup", command[2]))
            return 0
        payload = json.loads(Path(command[-1]).read_text(encoding="utf8"))
        stages.append((Path(command[1]).parent.name, payload))
        sf.write(payload["output"], np.zeros((44100, 2), dtype=np.float32) + .1, 44100)
        return 0
    return render


class EnhanceTests(unittest.TestCase):
    def test_enhance_creates_a_new_take_that_keeps_its_source_identity(self):
        stages = []
        with studio() as url, patch.object(server, "run_child", side_effect=fake_worker(stages)):
            owner, guest = Browser(url), Browser(url)
            status, job = owner.submit(engine="chatterbox", text="[laugh] Hello there", device="cpu")
            self.assertEqual(status, 400)  # cue rejected for Chatterbox: the source take must be valid first
            status, job = owner.submit(engine="chatterbox", text="Hello there", device="cpu", seed=11)
            source = owner.wait(job["id"])["take"]
            self.assertEqual(guest.call("POST", "/api/enhance", {"id": source["id"]})[0], 404)
            status, enhanced = owner.call("POST", "/api/enhance", {"id": source["id"], "device": "cpu", "strength": .4})
            self.assertEqual(status, 202)
            take = owner.wait(enhanced["id"])["take"]
            self.assertTrue(take["enhanced"])
            self.assertEqual((take["enhanced_from"], take["engine"], take["text"], take["seed"]),
                             (source["id"], "chatterbox", "Hello there", 11))
            items = owner.call("GET", "/api/library?kind=studio")[1]["items"]
            self.assertEqual({item["id"] for item in items}, {source["id"], take["id"]})
            self.assertTrue(next(item for item in items if item["id"] == take["id"])["enhanced"])
            self.assertEqual(owner.call("POST", "/api/enhance", {"id": take["id"]})[0], 400)
        worker, payload = stages[-1]
        self.assertEqual(worker, "enhance")
        self.assertEqual(payload["strength"], .4)
        self.assertTrue(payload["input"].endswith(source["id"] + ".wav"))

    def test_enhance_refuses_design_auditions(self):
        with studio() as url, patch.object(server, "run_child", side_effect=fake_worker([])):
            owner = Browser(url)
            job = owner.submit(engine="design", text="Hello", direction="Warm narrator", device="cpu")[1]
            self.assertEqual(owner.wait(job["id"])["status"], "completed")
            self.assertEqual(owner.call("POST", "/api/enhance", {"id": job["id"]})[0], 400)


if __name__ == "__main__":
    unittest.main()
