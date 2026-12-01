"""Generate one local F5-TTS v1 Base take from a studio job."""
import os
import secrets
import sys
from pathlib import Path

os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["MPLBACKEND"] = "Agg"

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parents[1]))
from engine_runtime import UserFacingError, passages, progress, run_job


def run(job):
    import numpy as np
    import soundfile as sf
    from f5_tts.api import F5TTS

    text = job["text"].strip()
    if not 1 <= len(text) <= 5000:
        raise UserFacingError("Enter 1–5,000 characters of script.")
    reference = Path(job.get("voice_path") or ROOT / "ref.wav").resolve()
    transcript = (job.get("transcript") or "").strip()
    if not transcript and reference == ROOT / "ref.wav":
        transcript = (ROOT / "ref.txt").read_text(encoding="utf-8-sig").strip()
    if not transcript:
        raise UserFacingError("Enter the exact words spoken in the reference recording.")
    speed, steps = float(job.get("speed", 1)), int(job.get("steps", 32))
    if not .5 <= speed <= 2 or not 4 <= steps <= 64:
        raise UserFacingError("Use a speed from 0.5 to 2 and 4–64 inference steps.")
    device = job["device"]
    seed = int(job.get("seed", -1))
    if seed < 0:
        seed = secrets.randbelow(2**31)

    chunks = list(passages(text, 220, byte_limit=True))
    progress(job, "Loading F5-TTS and vocoder")
    model = F5TTS(
        ckpt_file=str(ROOT / "model/F5TTS_v1_Base/model_1250000.safetensors"),
        vocoder_local_path=str(ROOT / "model/vocos"), device=device,
    )
    with sf.SoundFile(job["output"], "w", model.target_sample_rate, 1, subtype="PCM_16") as stream:
        for index, passage in enumerate(chunks):
            progress(job, f"F5-TTS · passage {index+1} of {len(chunks)}")
            samples, sr, _ = model.infer(
                ref_file=str(reference), ref_text=transcript, gen_text=passage,
                speed=speed, nfe_step=steps, seed=seed + index, progress=None,
            )
            if sr != stream.samplerate or not len(samples) or not np.isfinite(samples).all():
                raise UserFacingError("F5 returned invalid audio. Check the reference and transcript.")
            if index:
                stream.write(np.zeros(round(sr * .15), dtype="float32"))
            stream.write(samples)


if __name__ == "__main__":
    run_job(run, "f5")
