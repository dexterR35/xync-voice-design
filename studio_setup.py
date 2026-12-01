"""Provision Xync Voice Design's Windows runtimes and pinned inference assets on first use."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen
import zipfile

ROOT = Path(__file__).resolve().parent
ENGINES = ROOT / "engines"
REQUIREMENTS = ROOT / "requirements"
CHATTER_MODELS = {
    "multilingual": ("5bb1f6ee58e50c3b8d408bc82a6d3740c2db6e18", ("ve.pt", "t3_mtl23ls_v2.safetensors", "s3gen.pt", "grapheme_mtl_merged_expanded_v1.json", "conds.pt", "Cangjie5_TC.json")),
    "chatterbox": ("5bb1f6ee58e50c3b8d408bc82a6d3740c2db6e18", (
        "ve.safetensors", "t3_cfg.safetensors", "s3gen.safetensors", "tokenizer.json", "conds.pt")),
    "turbo": ("749d1c1a46eb10492095d68fbcf55691ccf137cd", (
        "ve.safetensors", "t3_turbo_v1.safetensors", "s3gen_meanflow.safetensors", "conds.pt",
        "added_tokens.json", "tokenizer_config.json", "special_tokens_map.json", "merges.txt", "vocab.json")),
}
SOURCES = {
    "fish": ("fishaudio/fish-speech", "49985a34a7041bb350338735e2cb3291eef045d4", "src",
             "535f7b9b0a783ff65294e40f580988ab5dd193702df51c4262dc7756c8d3052d", "fish_speech"),
    "applio": ("IAHispano/Applio", "b04a24baec709cbfac1e4bb9e960dde730906b62", "upstream",
               "82f3084e229e64b01d424bc5f1c109bddf1b18a4ae6bbe317b21cd2850268152", "core.py"),
    "enhance": ("resemble-ai/resemble-enhance", "8e978149bfe8abab3eb77d965d579a111afdb0ff", "src",
                "057c28ca6f4cc6de22f7de9ddc7acd4ea779c06d90c5af5959693afde3302815", "resemble_enhance"),
}
MODULES = {
    "argos": "argostranslate ctranslate2 sentencepiece sacremoses packaging",
    "dubbing": "torch whisper soundfile sklearn resemblyzer",
    "core": "fastapi uvicorn python_multipart pydantic soundfile numpy huggingface_hub",
    "chatterbox": "torch torchaudio chatterbox transformers diffusers perth soundfile",
    "design": "qwen_tts torch torchaudio transformers soundfile",
    "kokoro": "kokoro_onnx onnxruntime soundfile",
    "f5": "f5_tts.api torch torchaudio transformers vocos soundfile pyarrow",
    "fish": "torch torchaudio transformers lightning dac hydra loralib soundfile",
    "applio": "torch torchaudio gradio transformers faiss soundfile onnxruntime",
    "enhance": "torch torchaudio omegaconf rich scipy matplotlib pandas tabulate yaml soundfile",
}


def chatter_snapshot(engine, offline=False):
    from huggingface_hub import snapshot_download
    revision, files = CHATTER_MODELS[engine]
    repo = "ResembleAI/chatterbox-turbo" if engine == "turbo" else "ResembleAI/chatterbox"
    options = dict(repo_id=repo, revision=revision, allow_patterns=list(files))
    try:
        directory = Path(snapshot_download(**options, local_files_only=True))
        if all((directory / name).is_file() and (directory / name).stat().st_size for name in files):
            return directory
    except FileNotFoundError:
        pass
    if offline:
        raise RuntimeError(f"Missing cached {engine} files. Run studio_setup.py {engine}.")
    return Path(snapshot_download(**options))


def digest(path):
    with path.open("rb") as data:
        return hashlib.file_digest(data, "sha256").hexdigest()


def progress(message):
    print(message, flush=True)
    if target := os.environ.get("STUDIO_SETUP_PROGRESS"):
        try:
            Path(target).write_text(message, encoding="utf8")
        except OSError:
            pass


def verified_download(url, target, expected_hash):
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(target.suffix + ".partial")
    with urlopen(url, timeout=90) as response, partial.open("wb") as output:
        shutil.copyfileobj(response, output, 1024 * 1024)
    if digest(partial) != expected_hash:
        raise ValueError(f"Checksum mismatch for {target.name}. Run setup again to retry.")
    partial.replace(target)


def prepare_source(engine):
    repo, revision, folder, checksum, sentinel = SOURCES[engine]
    target = ENGINES / engine / folder
    if (target / sentinel).exists():
        return
    if target.exists() and any(target.iterdir()):
        raise RuntimeError(f"Incomplete source at {target}. Move that directory aside and retry.")
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as work:
        work = Path(work)
        archive = work / "source.zip"
        verified_download(f"https://codeload.github.com/{repo}/zip/{revision}", archive, checksum)
        with zipfile.ZipFile(archive) as source:
            source.extractall(work)
        unpacked = work / (repo.split("/")[1] + "-" + revision)
        if not (unpacked / sentinel).exists():
            raise ValueError(f"Incomplete source archive for {engine}")
        if target.exists():
            target.rmdir()
        unpacked.rename(target)


def uv_path():
    local = ROOT / ".studio-tools/uv.exe"
    found = str(local) if local.is_file() else shutil.which("uv")
    if not found:
        raise RuntimeError("Open Start Studio.cmd to install the package manager.")
    return found


def torch_backend():
    override = os.getenv("STUDIO_TORCH_BACKEND")
    if override:
        if override not in {"cpu", "cu128"}:
            raise ValueError("STUDIO_TORCH_BACKEND must be cpu or cu128.")
        return override
    try:
        gpu = subprocess.run(["nvidia-smi", "-L"], capture_output=True, text=True, timeout=8)
        return "cu128" if gpu.returncode == 0 and "GPU " in gpu.stdout else "cpu"
    except (OSError, subprocess.TimeoutExpired):
        return "cpu"


def interpreter(root):
    return root / ".venv/Scripts/python.exe"


def retire_legacy_paths(engine, root):
    filename = {"core": "chatterbox_dependencies.pth", "fish": "studio.pth", "f5": "studio.pth"}.get(engine)
    if filename:
        path = root / ".venv/Lib/site-packages" / filename
        if path.is_file():
            entries = path.read_text(encoding="utf-8-sig").lower().replace("\\", "/")
            if "/maxvoice/.venv-chatterbox/" in entries:
                path.rename(path.with_name(f"{filename}.previous-{time.time_ns()}"))


def install_runtime(engine):
    root = ROOT if engine == "core" else ENGINES / engine
    py = interpreter(root)
    # Historical copies used .pth references into another project. Only count dependencies
    # inside this interpreter's own environment so moving the studio remains supported.
    probe = ("from importlib.util import find_spec; from importlib.metadata import version; from pathlib import Path; import sys; "
             "ok=all((s:=find_spec(n)) and s.origin and Path(s.origin).resolve().is_relative_to(sys.prefix) "
             "for n in sys.argv[2:]); "
             "ok=ok and (not sys.argv[1] or version('torch').endswith('+' + sys.argv[1])); "
             "sys.exit(0 if ok else 1)")
    backend = torch_backend() if engine not in {"core", "kokoro", "argos"} else ""
    manifest = REQUIREMENTS / (engine + ".txt")
    definitions = [manifest] if engine != "applio" else [
        root / "upstream/requirements.txt", root / "upstream/requirements-engine.txt"]
    # Changing an inference-only package pin must also refresh an existing install.
    inference_package = {"chatterbox": "chatterbox-tts==0.1.7", "f5": "f5-tts==1.2.0",
                         "dubbing": "resemblyzer==0.1.4", "argos": "argostranslate==1.11.0"}.get(engine)
    signature = hashlib.sha256(("runtime-v1:" + backend + ":" + str(inference_package)).encode())
    for definition in definitions:
        signature.update(definition.read_bytes())
    stamp = root / ".venv/.formant-runtime"
    def healthy():
        try:
            return py.is_file() and subprocess.run([py, "-I", "-c", probe, backend, *MODULES[engine].split()],
                                                    capture_output=True).returncode == 0
        except OSError:
            return False
    if stamp.is_file() and stamp.read_text(encoding="ascii") == signature.hexdigest() and healthy():
        retire_legacy_paths(engine, root)
        return
    root.mkdir(exist_ok=True, parents=True)
    uv = uv_path()
    if not py.exists() or subprocess.run([py, "-I", "-c", "pass"], capture_output=True).returncode:
        venv = root / ".venv"
        if venv.exists():
            venv.rename(root / (".venv.previous-" + str(time.time_ns())))
        subprocess.run([uv, "venv", "--python", sys._base_executable, venv], check=True)
    progress(f"Installing the {engine} runtime")
    install = [uv, "pip", "install", "--python", str(py)]
    if backend:
        install.extend(["--torch-backend", backend])
    with tempfile.TemporaryDirectory() as work:
        requirements = manifest
        if engine == "applio":
            upstream = root / "upstream"
            requirements = upstream / "requirements.txt"
            if backend == "cpu":
                lines = (upstream / "requirements-engine.txt").read_text().splitlines()
                lines = [line for line in lines if not line.startswith(("nvidia-", "onnxruntime-gpu"))]
                lines += ["onnxruntime>=1.17", "gradio==6.20.0", "pypresence==4.6.2"]
                requirements = Path(work) / "requirements.txt"
                requirements.write_text("\n".join(lines), encoding="utf8")
        if engine == "fish":
            # The codec's vintage protobuf cap conflicts with TensorBoard on Python 3.12.
            overrides = Path(work) / "overrides.txt"
            overrides.write_text("protobuf==6.33.6\n", encoding="utf8")
            install.extend(["--overrides", str(overrides)])
        versions = []
        if backend:
            version = "2.11.0" if engine == "applio" else "2.7.1"
            versions = [f"{lib}=={version}+{backend}" for lib in ("torch", "torchaudio")]
        subprocess.run([*install, "-r", requirements, *versions], check=True)
        if inference_package:
            subprocess.run([uv, "pip", "install", "--python", py, "--no-deps", inference_package], check=True)
    if not healthy():
        raise RuntimeError(f"{engine} dependencies are incomplete. Review the installer output and retry.")
    retire_legacy_paths(engine, root)
    if engine == "f5":
        subprocess.run([py, "-I", "-c", "from f5_tts.api import F5TTS"], check=True)
    stamp.write_text(signature.hexdigest(), encoding="ascii")


def model_assets(engine, target_dir, disk_paths=None):
    """Hash existing files once and after changes, then reuse their verified size/mtime."""
    from huggingface_hub import hf_hub_download
    manifest = json.loads((REQUIREMENTS / "model-files.json").read_text())[engine]
    target_dir.mkdir(parents=True, exist_ok=True)
    marker = ROOT / ".studio-tools/verified" / (engine + ".json")
    try:
        previous = json.loads(marker.read_text(encoding="utf8"))
    except (OSError, ValueError):
        previous = {}
    current = {}
    for name, (size, checksum) in manifest["files"].items():
        target = target_dir / (disk_paths[name] if disk_paths else name)
        info = target.stat() if target.is_file() else None
        entry = [checksum, size, info.st_mtime_ns] if info else None
        if info and info.st_size == size and (previous.get(name) == entry or digest(target) == checksum):
            current[name] = entry
            continue
        progress(f"Downloading {Path(name).name} ({size / 2**20:.1f} MiB)")
        # The Hub resumes partial downloads. Local-dir mode avoids a second copy of
        # multi-gigabyte checkpoints. Applio uses a different on-disk directory layout.
        if disk_paths or "release_url" in manifest:
            origin = manifest.get("release_url")
            if origin is None:
                origin = f"https://huggingface.co/{manifest['repo']}/resolve/{manifest['revision']}"
            url = f"{origin}/{name}"
            verified_download(url, target, checksum)
        else:
            file = Path(hf_hub_download(manifest["repo"], name, revision=manifest["revision"],
                                        local_dir=target_dir, force_download=bool(info)))
            if file.stat().st_size != size or digest(file) != checksum:
                raise RuntimeError(f"Downloaded {name} failed verification. Retry setup.")
        current[name] = [checksum, size, target.stat().st_mtime_ns]
    if current != previous:
        marker.parent.mkdir(parents=True, exist_ok=True)
        pending = marker.with_suffix(".tmp")
        pending.write_text(json.dumps(current), encoding="utf8")
        pending.replace(marker)


APPLIO_PATHS = {
    "Resources/ffmpeg.exe": "ffmpeg.exe",
    "Resources/ffprobe.exe": "ffprobe.exe",
    "Resources/predictors/rmvpe.pt": "rvc/models/predictors/rmvpe.pt",
    "Resources/embedders/contentvec/config.json": "rvc/models/embedders/contentvec/config.json",
    "Resources/embedders/contentvec/pytorch_model.bin": "rvc/models/embedders/contentvec/pytorch_model.bin",
    "Resources/pretrained_v2/f0G40k.pth": "rvc/models/pretraineds/hifi-gan/f0G40k.pth",
}


def setup(engine):
    runtime = "chatterbox" if engine == "turbo" else engine
    progress(f"Checking the {runtime} runtime")
    if runtime in SOURCES:
        prepare_source(runtime)
    install_runtime(runtime)
    if engine != "core":
        progress(f"Preparing {engine} model files")
    root = ENGINES / engine
    if engine in CHATTER_MODELS:
        chatter_snapshot(engine)
    elif engine == "design":
        model_assets(engine, root / "model")
    elif engine == "kokoro":
        model_assets("kokoro", root / "assets")
    elif engine == "f5":
        model_assets("f5", root / "model")
        model_assets("vocos", root / "model/vocos")
    elif engine == "fish":
        model_assets("fish", root / "weights")
    elif engine == "enhance":
        model_assets("enhance", root / "model")
    elif engine == "applio":
        model_assets("applio", root / "upstream", APPLIO_PATHS)
        if not (root / "models/RVC Base.pth").is_file() or not (root / "upstream/assets/config.json").is_file():
            subprocess.run([interpreter(root), root / "prepare.py", "--export"], check=True)


def launch_server():
    port = int(os.getenv("STUDIO_PORT", "7865"))
    suffix = "" if port == 7865 else f"-{port}"
    # Explicit handles keep the detached server independent of the launcher's
    # console and pipes, including launches from a shortcut or another process.
    with (ROOT / f"server{suffix}.log").open("wb") as stdout, (ROOT / f"engine{suffix}.log").open("wb") as stderr:
        child = subprocess.Popen([sys.executable, ROOT / "server.py"], cwd=ROOT, stdin=subprocess.DEVNULL,
                                 stdout=stdout, stderr=stderr, close_fds=True,
                                 env={**os.environ, "PYTHONUTF8":"1", "PYTHONIOENCODING":"utf-8"},
                                 creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP)
    print(child.pid)


@contextmanager
def setup_lock(engine):
    import msvcrt
    key = hashlib.sha256(f"{ROOT}:{engine}".encode()).hexdigest()[:24]
    with (Path(tempfile.gettempdir()) / f"formant-{key}.lock").open("a+b") as handle:
        handle.seek(0)
        while True:
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except PermissionError:
                time.sleep(.5)
        try:
            yield
        finally:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("engine", choices=[*MODULES, "turbo", "serve"])
    parser.add_argument("--voice", help="A catalogued Applio checkpoint to install alongside its runtime.")
    parser.add_argument("--preload", action="store_true", help="Also prepare the Whisper base transcription model.")
    args = parser.parse_args()
    selected = args.engine
    if selected == "serve":
        launch_server()
    else:
        with setup_lock("chatterbox" if selected == "turbo" else selected):
            setup(selected)
            if selected == "dubbing" and args.preload:
                progress("Preparing Whisper base for offline transcription")
                subprocess.run([interpreter(ENGINES / selected), "-I", "-c",
                                "import sys, whisper; whisper.load_model('base', device='cpu', download_root=sys.argv[1])",
                                str(ENGINES / selected / "models")], check=True)
            if selected == "applio" and args.voice:
                from rvc_catalog import install
                install(args.voice)
