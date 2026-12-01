"""Formant's host-only Applio training workspace."""
import html
import asyncio
from urllib.request import urlopen
import inspect
import json
import pickle
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from functools import wraps
from pathlib import Path

ENGINE = Path(__file__).resolve().parent
ROOT = ENGINE.parents[1]
UPSTREAM = ENGINE / "upstream"
MODELS = ENGINE / "models"
LOGS = UPSTREAM / "logs"
os.environ["GRADIO_ANALYTICS_ENABLED"] = "False"
os.environ["APPLIO_CONFIG_FILE"] = str(UPSTREAM / "assets/config.json")
os.environ["APPLIO_LOGS_DIR"] = str(LOGS)
os.chdir(UPSTREAM)
sys.path[:0] = [str(ROOT), str(UPSTREAM), str(ENGINE)]

import gradio as gr
import psutil
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import FileResponse, JSONResponse
from studio_compute import compute_slot
from engine_runtime import cuda_retryable
from training_views import header, markup, sidebar, stage

LOGS.mkdir(exist_ok=True)
MODELS.mkdir(exist_ok=True)
from tabs.train import train as training
import core

stop_event = threading.Event()
training_guard = threading.Lock()
current_training = None


def safe_name(name):
    if (not isinstance(name, str) or not re.fullmatch(r"[\w-][\w .-]{0,79}", name)
            or name.endswith((" ", ".")) or Path(name).is_reserved()):
        raise gr.Error("Use a folder name with up to 80 letters, numbers, spaces, dashes or underscores.")
    return name


def under(child, parent):
    resolved = Path(child).resolve()
    if not resolved.is_relative_to(Path(parent).resolve()) or resolved == Path(parent).resolve():
        raise gr.Error("Choose a file or folder in the training workspace.")
    return resolved


def check_stop():
    if stop_event.is_set():
        raise gr.Error("Training cancelled.")


def reserve_compute(operation, *, is_training=False):
    """Apply the same device reservation to the actual blocking Applio commands."""
    signature = inspect.signature(operation)

    @wraps(operation)
    def run(*args, **kwargs):
        global current_training
        bound = signature.bind(*args, **kwargs)
        settings = bound.arguments
        model = safe_name(settings["model_name"])
        under(LOGS / model, LOGS)
        if "dataset_path" in settings and (not settings["dataset_path"] or not Path(settings["dataset_path"]).is_dir()):
            raise gr.Error("Choose a dataset folder containing your recordings.")
        if settings.get("custom_pretrained"):
            for field in ("g_pretrained_path", "d_pretrained_path"):
                if not settings.get(field):
                    raise gr.Error("Select both custom pretrained models.")
                under(settings[field], training.pretraineds_custom_path)
        if settings.get("embedder_model") == "custom":
            if not settings.get("embedder_model_custom"):
                raise gr.Error("Choose a custom embedder.")
            under(settings["embedder_model_custom"], training.custom_embedder_root)
        if settings.get("shutdown_check"):
            raise gr.Error("Automatic PC shutdown is unavailable in the shared studio.")
        if is_training:
            with training_guard:
                current_training = model
                stop_event.clear()
        try:
            gr.Info("Waiting for the studio compute slot…")
            with compute_slot(check=check_stop if is_training else None):
                return operation(*bound.args, **bound.kwargs)
        finally:
            if is_training:
                with training_guard:
                    current_training = None
                    stop_event.clear()

    return run


def stop_training(model_name):
    model = safe_name(model_name)
    with training_guard:
        if current_training != model:
            return gr.Info("There is no active training run for this model.")
        stop_event.set()
    gr.Info("Training cancellation requested.")


upstream_run = core.run_quiet


def cancellable_process(command, options):
    check_stop()
    if os.name == "nt":
        options.setdefault("creationflags", subprocess.CREATE_NO_WINDOW)
    with psutil.Popen(command, **options) as process:
        while process.poll() is None:
            if stop_event.wait(.25):
                try:
                    children = process.children(recursive=True)
                    process.kill()
                except psutil.NoSuchProcess:
                    children = []
                for child in children:
                    try:
                        child.kill()
                    except psutil.NoSuchProcess:
                        pass
                process.wait()
                psutil.wait_procs(children, timeout=5)
                check_stop()
        check_stop()
        return subprocess.CompletedProcess(command, process.returncode)


def run_command(command, **options):
    if len(command) < 2:
        return upstream_run(command, **options)
    script = Path(command[1])
    training_job = script == UPSTREAM / "rvc/train/train.py"
    extraction_job = script == UPSTREAM / "rvc/train/extract/extract.py"
    if not (training_job or extraction_job):
        if current_training and script == UPSTREAM / "rvc/train/process/extract_index.py":
            return cancellable_process(command, options)
        return upstream_run(command, **options)

    command = list(command)
    gpu_arg = 7 if training_job else 5
    env = dict(options.get("env") or os.environ)
    env.update(PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
    use_cpu = command[gpu_arg] == "-" or env.get("CUDA_VISIBLE_DEVICES") == "-1"
    for attempt in range(2):
        if use_cpu:
            command[gpu_arg] = "-"
            env["CUDA_VISIBLE_DEVICES"] = "-1"
            if training_job:
                command[12] = "False"  # CPU training cannot cache batches on the GPU.
                if attempt:
                    command[13] = "False"  # Retain checkpoints from the interrupted GPU run.
        with tempfile.TemporaryFile() as output:
            kwargs = {**options, "env":env, "stdout":output, "stderr":subprocess.STDOUT}
            result = cancellable_process(command, kwargs) if training_job else upstream_run(command, **kwargs)
            output.seek(max(0, output.seek(0, os.SEEK_END) - 64000))
            detail = output.read().decode("utf8", errors="replace")
            if detail:
                print(detail, file=sys.stderr, flush=True)
        if result.returncode and "Not enough data present in the training set" in detail:
            raise gr.Error("Applio needs at least three batches of usable audio. Lower the batch size or add recordings and extract the features again.")
        if result.returncode == 0 or use_cpu or not cuda_retryable(RuntimeError(detail)):
            return result
        gr.Info("NVIDIA could not complete this step. Retrying on the CPU.")
        use_cpu = True


core.run_quiet = run_command


# The upstream builders look up these callables when their buttons run. All
# four call blocking subprocesses, including index creation at the end of train.
for name in ("run_preprocess_script", "run_extract_script", "run_train_script", "run_index_script"):
    setattr(training, name, reserve_compute(getattr(training, name), is_training=name == "run_train_script"))
training.stop_train = stop_training

save_dataset_audio = training.save_drop_dataset_audio
save_embedder = training.create_folder_and_move_files


def save_dataset_file(file, name):
    name = safe_name(name)
    under(Path(training.datasets_path) / name, training.datasets_path)
    return save_dataset_audio(file, name)


def save_embedder_files(name, weights, config):
    name = safe_name(name)
    under(Path(training.custom_embedder_root) / name, training.custom_embedder_root)
    return save_embedder(name, weights, config)


training.save_drop_dataset_audio = save_dataset_file
training.create_folder_and_move_files = save_embedder_files


def exports():
    return sorted(str(file.relative_to(LOGS)) for file in LOGS.glob("*/*.pth")
                  if file.is_file() and file.resolve().is_relative_to(LOGS)
                  and not file.name.startswith(("G_", "D_")))


def refresh_exports():
    choices = exports()
    return gr.Dropdown(choices=choices, value=choices[0] if len(choices) == 1 else None,
                       interactive=bool(choices))


def trained_speakers(checkpoint, project):
    import torch

    try:
        state = torch.load(checkpoint, weights_only=True, map_location="meta")
    except (OSError, RuntimeError, ValueError, EOFError, pickle.UnpicklingError) as error:
        raise gr.Error("Could not read this inference checkpoint safely. Choose a finished RVC export.") from error
    weights = state.get("weight") if isinstance(state, dict) else None
    embedding = weights.get("emb_g.weight") if isinstance(weights, dict) else None
    if not isinstance(embedding, torch.Tensor) or embedding.ndim != 2:
        raise gr.Error("This checkpoint has no RVC speaker embedding. Choose an exported inference checkpoint.")
    rows = embedding.shape[0]
    count = state.get("speakers_id")
    info = project / "model_info.json"
    if count is None and info.is_file() and info.stat().st_size <= 1_000_000:
        try:
            metadata = json.loads(under(info, LOGS).read_text(encoding="utf8"))
            if isinstance(metadata, dict):
                count = metadata.get("speakers_id")
        except (UnicodeError, ValueError):
            pass
    if type(count) is not int or not 1 <= count <= rows:
        count = None
    # Pretrained weights can have many unused embeddings. Only publish identities
    # found in the training set or explicitly advertised by the trained model.
    sids = set()
    filelist = project / "filelist.txt"
    if filelist.is_file():
        with under(filelist, LOGS).open(encoding="utf8", errors="replace") as lines:
            for line in lines:
                field = line.rstrip().rpartition("|")[2]
                if field.isascii() and field.isdigit() and len(field) <= 6 and int(field) < rows:
                    sids.add(int(field))
    if count and len(sids) != count:
        sids = range(count)
    if len(sids) > 4096:
        raise gr.Error("This checkpoint exceeds the studio limit of 4,096 speaker identities.")
    ids = sorted(sids)
    if not ids or ids == [0]:
        return []
    return [{"sid": sid, "name": f"Speaker {sid}"} for sid in ids]


def add_to_studio(selected):
    if selected not in exports():
        raise gr.Error("Choose a finished inference checkpoint. Train and export a model first.")
    file = under(LOGS / selected, LOGS)
    destination = MODELS / file.name
    indices = [p for p in file.parent.glob("*.index") if p.is_file() and not p.name.startswith("trained_")]
    matching_index = file.with_suffix(".index")
    project_index = file.parent / (file.parent.name + ".index")
    index = next((p for p in [matching_index, project_index] if p in indices), None)
    if index is None and len(indices) == 1:
        index = indices[0]
    if len(indices) > 1 and index is None:
        raise gr.Error("Several indexes were found. Give the matching .index the same stem as the checkpoint.")
    if any(path.exists() for path in (destination, destination.with_suffix(".index"), destination.with_suffix(".speakers.json"))):
        raise gr.Error("A voice, index or speaker list with this name is already in the studio library.")
    # Publish the model last, so a queued conversion sees all of its sidecars.
    with tempfile.TemporaryDirectory(dir=MODELS) as folder:
        staged_model = Path(folder) / file.name
        shutil.copyfile(file, staged_model)
        sidecars = []
        if index:
            staged_index = staged_model.with_suffix(".index")
            shutil.copyfile(under(index, LOGS), staged_index)
            sidecars.append(staged_index)
        speakers = trained_speakers(staged_model, file.parent)
        if speakers:
            manifest = staged_model.with_suffix(".speakers.json")
            manifest.write_text(json.dumps(speakers, ensure_ascii=False, indent=2), encoding="utf8")
            sidecars.append(manifest)
        published = []
        try:
            for sidecar in sidecars:
                final = MODELS / sidecar.name
                os.link(sidecar, final)
                published.append(final)
            os.link(staged_model, destination)
        except OSError as error:
            for item in published:
                item.unlink(missing_ok=True)
            raise gr.Error("Could not publish this voice. Check the model name and library permissions.") from error
    detail = f" with {len(speakers)} selectable speakers" if len(speakers) > 1 else ""
    return f"Added {destination.stem}{detail}. In Voice Studio, choose Applio / RVC and refresh trained voices."


studio_host = html.escape(os.getenv("STUDIO_HOST", "127.0.0.1"), quote=True)
studio_scheme = "https" if os.getenv("STUDIO_TLS_CERT") else "http"
studio_url = f"{studio_scheme}://{studio_host}:{int(os.getenv('STUDIO_PORT', '7865'))}/"

static = ROOT / "static"
assets = {name: static / name for name in ("palette.css", "training.css", "training.js", "studio-components.js", "studio-components.css", "workspace-nav.js")}
assets["dm-sans.ttf"] = static / "font/dm-sans.ttf"
training.step_card = stage

with gr.Blocks(title="Formant · Applio training · Studio v2") as ui:
    markup(header(studio_url), elem_id="formant-heading")
    with gr.Row(elem_id="ft-workspace", equal_height=False):
        gpu = training.get_gpu_info()
        if gpu.startswith("Unfortunately"):
            gpu = "CPU · no compatible training GPU"
        with gr.Column(scale=0, min_width=0, elem_id="ft-navigation"):
            markup(sidebar(gpu))
        with gr.Column(scale=1, min_width=0, elem_id="ft-workbench"):
            training.train_tab()
            with stage(6):
                choices = exports()
                selected = gr.Dropdown(choices=choices, value=choices[0] if len(choices) == 1 else None,
                                       label="Exported checkpoint", interactive=bool(choices),
                                       info="Finished inference checkpoints appear here after training.")
                with gr.Row():
                    refresh = gr.Button("Refresh exports", elem_id="ft-refresh-exports")
                    add = gr.Button("Add voice to studio", variant="primary")
                result = gr.Textbox(label="Library status", interactive=False)
                refresh.click(refresh_exports, outputs=selected)
                add.click(add_to_studio, inputs=selected, outputs=result)
    for component in ui.blocks.values():
        label = getattr(component, "label", None)
        if label == training.i18n("Shutdown after finishing"):
            component.visible = False
        for field, key in (("Model Name", "name"), ("Sampling Rate", "rate"), ("Vocoder", "vocoder")):
            if label == training.i18n(field):
                component.elem_id = "ft-input-" + key
        if label == training.i18n("Vocoder") and training.i18n("Vocoder") == "Vocoder":
            component.info = "HiFi-GAN works with RVC clients. RefineGAN uses the Applio architecture."


def launch(port=6969, **options):
    theme = gr.themes.Base(primary_hue="orange", secondary_hue="stone", neutral_hue="stone",
                           font=["DM Sans", "Segoe UI", "Arial", "sans-serif"],
                           font_mono=["Consolas", "monospace"]).set(
        body_background_fill="#f5f5f2", body_text_color="#252621",
        block_background_fill="#ffffff", block_label_text_color="#30352c",
        block_info_text_color="#55604f", body_text_color_subdued="#586153",
        button_primary_background_fill="#ff855e", button_primary_background_fill_hover="#ff9977",
        button_primary_text_color="#28261f", block_border_color="#ddded7",
        input_background_fill="#fafbf8", input_border_color="#cdd2c7",
        checkbox_background_color_selected="#bd5938", slider_color="#dd7958",
        button_secondary_background_fill="#f5f6f1", button_secondary_text_color="#384034",
    )
    for name in vars(theme).copy():
        if name.endswith("_dark") and hasattr(theme, name[:-5]):
            setattr(theme, name, getattr(theme, name[:-5]))

    async def studio_views(request, call_next):
        if request.method in {"GET", "HEAD"}:
            if request.url.path == "/formant-assets/engine-status":
                def status():
                    with urlopen(studio_url + "api/status",timeout=3) as response:
                        return json.load(response)
                try:
                    return JSONResponse(await asyncio.to_thread(status),headers={"Cache-Control":"no-store"})
                except (OSError,ValueError):
                    return JSONResponse({"detail":"Studio offline"},status_code=503)
            if request.url.path.startswith("/formant-assets/"):
                file = assets.get(request.url.path.removeprefix("/formant-assets/"))
                if file:
                    return FileResponse(file, headers={"Cache-Control": "no-cache"})
                return JSONResponse({"detail": "Asset unavailable."}, 404)
        return await call_next(request)

    async def same_origin(request, call_next):
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            origin = request.headers.get("origin")
            if ((origin and origin != f"{request.url.scheme}://{request.headers.get('host')}")
                    or request.headers.get("sec-fetch-site") == "cross-site"):
                return JSONResponse({"detail": "Open the local training workspace."}, 403)
        return await call_next(request)

    return ui.launch(server_name="127.0.0.1", server_port=port, share=False, inbrowser=False,
                     head='<link rel="stylesheet" href="/formant-assets/studio-components.css"><script defer src="/formant-assets/studio-components.js"></script><script defer src="/formant-assets/workspace-nav.js"></script><link rel="stylesheet" href="/formant-assets/training.css"><script defer src="/formant-assets/training.js"></script>',
                     theme=theme, footer_links=[],
                     enable_monitoring=False, max_file_size="256mb",
                     app_kwargs={"middleware": [Middleware(TrustedHostMiddleware,
                                                           allowed_hosts=["localhost", "127.0.0.1"]),
                                                Middleware(BaseHTTPMiddleware, dispatch=same_origin),
                                                Middleware(BaseHTTPMiddleware, dispatch=studio_views)]},
                     **options)


if __name__ == "__main__":
    launch()

