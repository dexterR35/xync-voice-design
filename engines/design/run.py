"""Render a locally prompted voice using Qwen3-TTS VoiceDesign."""
import os
from pathlib import Path
import sys

ENGINE = Path(__file__).resolve().parent
ROOT = ENGINE.parents[1]
sys.path.insert(0, str(ROOT))
os.environ["HF_HUB_OFFLINE"] = "1"
from engine_runtime import UserFacingError, progress, run_job


def load_model(device):
    import torch
    from qwen_tts import Qwen3TTSModel
    precision = torch.float32
    if device == "cuda":
        precision = torch.bfloat16 if torch.cuda.is_bf16_supported(including_emulation=False) else torch.float16
    return Qwen3TTSModel.from_pretrained(str(ENGINE / "model"), device_map=device,
                                         dtype=precision, attn_implementation="sdpa", local_files_only=True)


def synthesize(model, job):
    import numpy as np
    import soundfile as sf
    import torch
    torch.manual_seed(job["seed"])
    progress(job, "Designing the voice and recording the audition")
    with torch.inference_mode():
        clips, rate = model.generate_voice_design(text=job["text"], instruct=job["direction"],
                                                  language=job["language"], max_new_tokens=450,
                                                  temperature=job.get("temperature", .8))
    audio = np.asarray(clips[0], dtype=np.float32).reshape(-1)
    if not audio.size or not np.isfinite(audio).all() or np.max(np.abs(audio)) < .001:
        raise UserFacingError("The design model returned no usable speech. Try a different direction.")
    sf.write(job["output"], audio, rate, subtype="PCM_16")


def render(job):
    progress(job, "Loading Qwen3-TTS VoiceDesign")
    synthesize(load_model(job["device"]), job)


if __name__ == "__main__":
    if sys.argv[1:] == ["--starters"]:
        import torch
        from studio_compute import compute_slot
        from voice_catalog import starter_voices
        destination = ROOT / "static/design-samples"
        destination.mkdir(exist_ok=True)
        for item in starter_voices():
            path = destination / (item["id"] + ".wav")
            if not path.exists():
                with compute_slot():
                    model = load_model("cuda" if torch.cuda.is_available() else "cpu")
                    print("Generating", item["name"], flush=True)
                    synthesize(model, {"seed": item["seed"], "text": item["transcript"], "direction": item["prompt"],
                                       "language": item["language"], "output": path})
                    del model
                    if torch.cuda.is_available():
                        torch.cuda.empty_cache()
    else:
        run_job(render, "design")
