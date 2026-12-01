"""Prepare the existing studio script assistant on first use, on the host PC."""
import json
import logging
import os
import shutil
import subprocess
import tempfile
import time
import zipfile
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from studio_setup import ROOT, setup_lock, verified_download

MODEL = "qwen3:8b"
SERVICE = "http://127.0.0.1:11434"
OLLAMA_ZIP = "https://github.com/ollama/ollama/releases/download/v0.40.19/ollama-windows-amd64.zip"
OLLAMA_SHA256 = "0114b9f103d783b96f14390cf7f11d0fa360040b3ee9941f370fdee503cca308"


def api(path, payload=None, timeout=5):
    data = None if payload is None else json.dumps(payload).encode()
    request = Request(SERVICE + path, data=data, headers={"Content-Type": "application/json"})
    # Audio scripts and Ollama requests stay on loopback even with a system proxy.
    with build_opener(ProxyHandler({})).open(request, timeout=timeout) as response:
        return json.load(response)


def available():
    try:
        return bool(api("/api/version", timeout=2).get("version"))
    except (OSError, ValueError):
        return False


def chat(payload, timeout, on_cpu_retry=None):
    """Allow Ollama to place layers automatically and retry an accelerator failure on CPU."""
    try:
        return api("/api/chat", payload, timeout=timeout)
    except HTTPError as exc:
        detail = exc.read(4096).lower()
        if payload["options"].get("num_gpu") == 0 or exc.code < 500 or not any(
            kind in detail for kind in (b"cuda", b"gpu", b"memory", b"runner process", b"allocate")
        ):
            raise
    if on_cpu_retry:
        on_cpu_retry()
    payload["options"]["num_gpu"] = 0
    return api("/api/chat", payload, timeout=timeout)


def executable():
    existing = shutil.which("ollama")
    if existing:
        return Path(existing)
    tools = ROOT / ".studio-tools"
    folder = tools / "ollama-v0.40.19"
    binary = folder / "ollama.exe"
    if not binary.is_file():
        tools.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=tools) as temp:
            archive = Path(temp) / "ollama.zip"
            verified_download(OLLAMA_ZIP, archive, OLLAMA_SHA256)
            staged = Path(temp) / "runtime"
            with zipfile.ZipFile(archive) as bundle:
                bundle.extractall(staged)
            if not (staged / "ollama.exe").is_file():
                raise RuntimeError("Incomplete Ollama distribution")
            staged.rename(folder)
    return binary


def prepare():
    with setup_lock("ollama"):
        if not available():
            binary = executable()
            env = {k: v for k, v in os.environ.items() if k != "STUDIO_PASSWORD"}
            env.update(OLLAMA_HOST="127.0.0.1:11434", OLLAMA_NO_CLOUD="1")
            with (ROOT / "assistant.log").open("a", encoding="utf8") as output:
                proc = subprocess.Popen([binary, "serve"], cwd=binary.parent, env=env, stdout=output,
                                        stderr=output, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            for _ in range(50):
                if available():
                    break
                if proc.poll() is not None:
                    raise RuntimeError("Ollama could not start. See assistant.log.")
                time.sleep(.2)
            if not available():
                raise RuntimeError("Ollama did not become ready. See assistant.log.")
        try:
            api("/api/show", {"model": MODEL})
        except HTTPError as exc:
            if exc.code != 404:
                raise
            logging.info("Downloading the script assistant model")
            result = api("/api/pull", {"model": MODEL, "stream": False}, timeout=7200)
            if result.get("status") != "success":
                raise RuntimeError("Ollama could not download the script assistant model.")
