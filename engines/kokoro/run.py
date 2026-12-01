import sys
from functools import lru_cache
from pathlib import Path

import numpy as np
import onnxruntime as ort
import soundfile as sf
from kokoro_onnx import Kokoro

BASE = Path(__file__).resolve().parent
ASSETS = BASE / "assets"
PREVIEWS = BASE.parents[1] / "static" / "previews"
sys.path.insert(0, str(BASE.parents[1]))
from engine_runtime import UserFacingError, run_job
from voice_catalog import KOKORO_GROUPS, LINES


@lru_cache(maxsize=2)
def east_asian_frontend(prefix):
    if prefix == "j":
        from misaki.ja import JAG2P
        return JAG2P(version="pyopenjtalk")
    from misaki.zh import ZHG2P
    return ZHG2P()


def render(job=None):
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 4
    opts.inter_op_num_threads = 1
    session = ort.InferenceSession(str(ASSETS / "kokoro-v1.0.onnx"), opts, providers=["CPUExecutionProvider"])
    engine = Kokoro.from_session(session, str(ASSETS / "voices-v1.0.bin"))
    if job is None:
        PREVIEWS.mkdir(exist_ok=True)
        jobs = [{"voice": voice, "text": LINES[voice[0]], "output": PREVIEWS / (voice + ".wav")}
                for voice in engine.voices.files if voice[0] in KOKORO_GROUPS]
    else:
        jobs = [job]
    for job in jobs:
        voice = job["voice"]
        if job.get("progress"):
            Path(job["progress"]).write_text("Synthesizing with Kokoro", encoding="utf8")
        if job.get("base_voice"):
            voice = job["base_voice"]
        prefix = voice[0]
        language = job.get("speech_language", "auto")
        if language != "auto":
            prefix = next(key for key, group in KOKORO_GROUPS.items() if group[1] == language)
        text = job["text"]
        phonemes = prefix in "jz"
        if phonemes:
            text, _ = east_asian_frontend(prefix)(text)
        wav, sr = engine.create(text, voice=voice, speed=job.get("speed", 1.0),
                                lang=KOKORO_GROUPS[prefix][1], is_phonemes=phonemes)
        if not len(wav) or not np.isfinite(wav).all():
            raise UserFacingError("No playable speech returned")
        if len(jobs) > 1:
            if len(wav) / sr <= 5:
                raise RuntimeError(f"{voice} preview is too short for Turbo conditioning.")
            print(f"{voice}: {len(wav) / sr:.1f}s", flush=True)
        sf.write(job["output"], wav, sr)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--previews":
        render()
    else:
        run_job(render, "kokoro")

