"""HTTP regressions for scheduling, cancellation, isolation and device recovery."""
import io
import json
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import ExitStack, contextmanager, nullcontext
from http.cookiejar import CookieJar
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, Request, build_opener

import numpy as np
import soundfile as sf
import uvicorn

import server
from render_queue import RenderQueue


class Browser:
    def __init__(self, url):
        self.url = url
        self.opener = build_opener(HTTPCookieProcessor(CookieJar()))
        assert self.call("GET", "/api/status")[0] == 200

    def call(self, method, path, payload=None, headers=None):
        data = None if payload is None else json.dumps(payload).encode()
        request = Request(self.url + path, data=data, method=method,
                          headers={"Content-Type": "application/json", **(headers or {})})
        try:
            response = self.opener.open(request, timeout=5)
        except HTTPError as exc:
            response = exc
        with response:
            body = response.read()
            return response.status, json.loads(body) if "json" in response.headers.get("content-type", "") else body

    def submit(self, **values):
        return self.call("POST", "/api/jobs", {"text": "test line", **values})

    def wait(self, key):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            code, job = self.call("GET", "/api/jobs/" + key)
            if code != 200 or job["status"] in {"completed", "cancelled", "failed"}:
                return job
            time.sleep(.02)
        raise AssertionError("Job did not finish")


@contextmanager
def studio():
    with ExitStack() as stack:
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        for name in ("TAKES", "SOURCES", "VOICES"):
            stack.enter_context(patch.object(server, name, root / name))
        sock = stack.enter_context(socket.socket())
        sock.bind(("127.0.0.1", 0))
        host = "127.0.0.1:" + str(sock.getsockname()[1])
        stack.enter_context(patch.object(server, "ALLOWED_HOSTS", {host}))
        stack.enter_context(patch.object(server, "LOCAL_ONLY", True))
        stack.enter_context(patch.object(server, "queue", RenderQueue(server.render)))
        stack.enter_context(patch.object(server, "compute_slot", lambda check=None, *, wait=True: nullcontext(True)))
        stack.enter_context(patch.object(server, "gpu_info", return_value=dict(cuda=True, gpu="test", total=8, used=0)))
        service = uvicorn.Server(uvicorn.Config(server.app, log_level="error", proxy_headers=False))
        thread = threading.Thread(target=service.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(200):
                if service.started:
                    break
                time.sleep(.01)
            assert service.started
            yield "http://" + host
        finally:
            service.should_exit = True
            thread.join(10)


class SharedStudioTests(unittest.TestCase):
    def test_training_and_render_processes_share_one_slot(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            shutil.copyfile(server.ROOT / "studio_compute.py", root / "studio_compute.py")
            script = ("from pathlib import Path\nfrom studio_compute import compute_slot\n"
                      "import sys,time\nPath(sys.argv[1] + '.ready').touch()\n"
                      "with compute_slot():\n Path(sys.argv[1]).touch()\n"
                      " while not Path('release').exists(): time.sleep(.02)\n")
            def worker(name):
                return subprocess.Popen([sys.executable, "-c", script, name], cwd=root)
            def wait_for(name):
                deadline = time.monotonic() + 5
                while not (root / name).exists():
                    if time.monotonic() > deadline:
                        self.fail("Compute slot test timed out")
                    time.sleep(.01)
            children = [worker("training")]
            try:
                wait_for("training")
                children.append(worker("render"))
                wait_for("render.ready")
                time.sleep(.3)
                self.assertFalse((root / "render").exists())
                (root / "release").touch()
                wait_for("render")
            finally:
                (root / "release").touch()
                for child in children:
                    child.wait(timeout=5)

    def test_ten_browsers_fifo_cancel_and_privacy(self):
        entered, release = threading.Event(), threading.Event()
        order = []

        def worker(command, cwd, log, job, timeout, *args, **kwargs):
            if "studio_setup.py" in str(command[1]):
                return 0
            entered.set()
            while not release.wait(.02):
                job.check()
            job.check()
            order.append(job.id)
            payload = json.loads(Path(command[-1]).read_text())
            sf.write(payload["output"], np.ones(2400) * .1, 24000)
            return 0

        with patch.object(server, "run_child", worker), studio() as url:
            users = [Browser(url) for _ in range(10)]
            ids = []
            try:
                for i, user in enumerate(users):
                    code, job = user.submit()
                    self.assertEqual(code, 202)
                    ids.append(job["id"])
                    if i == 0:
                        self.assertTrue(entered.wait(2))
                    else:
                        self.assertEqual(job["position"], i)
                self.assertEqual(users[9].call("GET", "/api/status")[1]["waiting"], 9)
                self.assertEqual(users[9].call("DELETE", "/api/jobs/" + ids[0])[0], 404)
                self.assertEqual(users[4].call("DELETE", "/api/jobs/" + ids[4])[1]["status"], "cancelled")
                self.assertEqual(users[0].call("POST", "/api/stop", {})[1]["stopped"], True)
                self.assertEqual(users[0].wait(ids[0])["status"], "cancelled")
            finally:
                release.set()
            self.assertEqual(users[-1].wait(ids[-1])["status"], "completed")
            self.assertEqual(order, ids[1:4] + ids[5:])
            self.assertEqual([item["id"] for item in users[-1].call("GET", "/api/history")[1]], [ids[-1]])
            self.assertEqual(users[0].call("GET", "/api/audio/" + ids[-1])[0], 404)
            self.assertEqual(users[0].call("DELETE", "/api/history/" + ids[-1])[0], 404)
            self.assertEqual(users[0].call("GET", "/api/history")[1], [])

    def test_cuda_failure_retries_once_with_same_seed(self):
        attempts = []

        def worker(command, cwd, log, job, timeout, *args, **kwargs):
            if "studio_setup.py" in str(command[1]):
                return 0
            payload = json.loads(Path(command[-1]).read_text())
            attempts.append((payload["device"], payload["seed"]))
            if payload["device"] == "cuda":
                Path(payload["output"]).write_bytes(b"partial")
                return 75
            self.assertFalse(Path(payload["output"]).exists())
            sf.write(payload["output"], np.zeros(1000), 24000)
            return 0

        with patch.object(server, "run_child", worker), studio() as url:
            user = Browser(url)
            code, take = user.call("POST", "/api/generate", {"text": "Hello", "device": "cuda", "seed": 42})
            self.assertEqual(code, 200)
            self.assertEqual(take["device"], "cpu")
            self.assertEqual(attempts, [("cuda", 42), ("cpu", 42)])
            with patch.object(server, "gpu_info", return_value={"cuda": False}):
                self.assertEqual(user.call("POST", "/api/generate", {"text": "Hi", "seed": 11})[0], 200)
                self.assertEqual(attempts[-1], ("cpu", 11))
            with patch.object(server, "gpu_info", return_value={"cuda": True, "used": 7.8, "total": 8}):
                _, take = user.call("POST", "/api/generate", {"text": "Limited VRAM", "seed": 12})
                self.assertEqual(attempts[-1], ("cpu", 12))
                self.assertIn("free memory", take["fallback"])

    def test_host_auth_origin_and_tag_validation(self):
        with studio() as url:
            user = Browser(url)
            self.assertEqual(user.call("GET", "/api/history", headers={"Host": "wrong.example"})[0], 403)
            self.assertEqual(user.call("POST", "/api/stop", {}, {"Origin": "https://elsewhere.example"})[0], 403)
            with patch.object(server, "LOCAL_ONLY", False), patch.object(server, "PASSWORD", "sample"):
                self.assertEqual(user.call("GET", "/api/health")[0], 200)
                self.assertEqual(user.call("GET", "/api/history")[0], 401)
                self.assertEqual(user.call("GET", "/api/history", headers={"Authorization": "Basic c3R1ZGlvOnNhbXBsZQ=="})[0], 200)
            code, response = user.submit(engine="chatterbox", text="[laugh] Hello")
            self.assertEqual(code, 400)
            self.assertIn("Turbo", response["detail"])

    def test_uploaded_reference_stays_private(self):
        with studio() as url:
            owner, guest = Browser(url), Browser(url)
            wav = io.BytesIO()
            sf.write(wav, np.ones(24000) * .1, 8000, format="WAV")
            body = (b'--studio\r\nContent-Disposition: form-data; name="file"; filename="actor.wav"\r\n'
                    b'Content-Type: audio/wav\r\n\r\n' + wav.getvalue() + b'\r\n--studio--\r\n')
            request = Request(url + "/api/voices", data=body, headers={"Content-Type": "multipart/form-data; boundary=studio"})
            with owner.opener.open(request) as response:
                key = json.load(response)["id"]
            self.assertIn(key, [v["id"] for v in owner.call("GET", "/api/voices")[1]])
            self.assertNotIn(key, [v["id"] for v in guest.call("GET", "/api/voices")[1]])
            self.assertEqual(guest.call("GET", "/api/voices/" + key)[0], 404)
            self.assertEqual(guest.submit(voice=key)[0], 400)
            self.assertEqual(guest.call("DELETE", "/api/voices/" + key)[0], 404)
            self.assertEqual(owner.call("DELETE", "/api/voices/" + key)[0], 200)
            request = Request(url + "/api/performance", data=body, headers={"Content-Type": "multipart/form-data; boundary=studio"})
            with owner.opener.open(request) as response:
                source = json.load(response)
            self.assertEqual(owner.call("GET", "/api/performance")[1][0]["id"], source["id"])
            self.assertTrue(owner.call("GET", source["url"])[1].startswith(b"RIFF"))
            self.assertEqual(guest.call("GET", "/api/performance")[1], [])
            self.assertEqual(guest.call("DELETE", source["url"])[0], 404)
            self.assertEqual(owner.call("DELETE", source["url"])[0], 200)


if __name__ == "__main__":
    unittest.main()
