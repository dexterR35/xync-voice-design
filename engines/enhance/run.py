"""Restore a generated take to studio quality with Resemble Enhance (MIT).

The enhancer denoises, then regenerates the waveform at 44.1 kHz with a latent flow-matching
model and a UnivNet vocoder. Upstream's package imports DeepSpeed and its data pipeline for
training; this worker loads only the inference modules from the pinned source in ./src.
"""
from dataclasses import fields
from pathlib import Path
import sys
import types

ENGINE = Path(__file__).resolve().parent
ROOT = ENGINE.parents[1]
RUN = ENGINE / "model" / "enhancer_stage2"
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ENGINE / "src"))
from engine_runtime import UserFacingError, progress, run_job

MAX_SECONDS = 20 * 60


def stub(name, **attributes):
    module = types.ModuleType(name)
    module.__dict__.update(attributes)
    sys.modules[name] = module
    return module


def import_enhancer():
    # Training-only helpers the enhancer module references at import time. Inference never calls them.
    stub("resemble_enhance.utils")
    stub("resemble_enhance.utils.distributed", global_leader_only=lambda fn=None, **_: fn if fn else (lambda f: f))
    # Outside training, upstream's TrainLoop reports no running loop and the model skips visualisation.
    stub("resemble_enhance.utils.train_loop", TrainLoop=types.SimpleNamespace(get_running_loop=lambda: None))
    from resemble_enhance.denoiser.denoiser import Denoiser
    from resemble_enhance.denoiser.hparams import HParams as DenoiserHParams
    # The stage-2 run trains its denoiser jointly, so a fresh module receives weights from the checkpoint.
    stub("resemble_enhance.denoiser.inference", load_denoiser=lambda run_dir, device: Denoiser(DenoiserHParams()))
    from resemble_enhance.enhancer.enhancer import Enhancer
    from resemble_enhance.enhancer.hparams import HParams
    from resemble_enhance.inference import inference
    return Enhancer, HParams, inference


def read_hparams(HParams):
    import yaml

    class Loader(yaml.SafeLoader):
        pass

    # The published file pickles training data folders as PosixPath, which Windows cannot build.
    Loader.add_constructor("tag:yaml.org,2002:python/object/apply:pathlib.PosixPath",
                           lambda loader, node: "/".join(loader.construct_sequence(node)))
    values = yaml.load((RUN / "hparams.yaml").read_text(encoding="utf8"), Loader=Loader)
    known = {field.name for field in fields(HParams)}
    return HParams(**{key: value for key, value in values.items() if key in known})


def load(device):
    import torch
    Enhancer, HParams, inference = import_enhancer()
    model = Enhancer(read_hparams(HParams))
    # DeepSpeed stores the generator weights under "module"; the file is pinned by SHA-256.
    checkpoint = torch.load(RUN / "ds/G/default/mp_rank_00_model_states.pt", map_location="cpu", weights_only=False)
    model.load_state_dict(checkpoint["module"])
    model.eval().to(device)
    return model, inference


def render(job):
    import numpy as np
    import soundfile as sf
    import torch
    info = sf.info(job["input"])
    if info.duration > MAX_SECONDS:
        raise UserFacingError("Enhance works on takes up to 20 minutes long.")
    audio, rate = sf.read(job["input"], dtype="float32", always_2d=True)
    speech = torch.from_numpy(audio.mean(axis=1))
    if not speech.numel() or speech.abs().max() < 1e-4:
        raise UserFacingError("This take is silent, so there is nothing to enhance.")
    progress(job, "Loading Resemble Enhance")
    model, inference = load(job["device"])
    # Light denoising suits generated speech; tau 0.5 is upstream's recommended prior temperature.
    model.configurate_(nfe=64, solver="midpoint", lambd=float(job.get("strength", .1)), tau=.5)
    torch.manual_seed(job["seed"])
    progress(job, "Restoring detail and clarity")
    with torch.inference_mode():
        enhanced, rate = inference(model=model, dwav=speech, sr=rate, device=job["device"])
    result = enhanced.float().cpu().numpy()
    if not np.isfinite(result).all() or np.max(np.abs(result)) < 1e-4:
        raise UserFacingError("Enhance returned no usable audio. Try the original take.")
    peak = float(np.max(np.abs(result)))
    if peak > .99:
        result = result * (.99 / peak)
    sf.write(job["output"], result, rate, subtype="PCM_16")


if __name__ == "__main__":
    run_job(render, "enhance")
