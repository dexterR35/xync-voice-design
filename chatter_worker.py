"""Render one Chatterbox take without importing or starting the studio server."""
import random
from pathlib import Path

from engine_runtime import UserFacingError, BRACKETS, passages, progress, run_job


def render(job):
    import numpy as np
    import soundfile as sf
    import torch
    from studio_setup import chatter_snapshot

    turbo = job["engine"] == "turbo"
    multilingual = not turbo and job.get("speech_language","auto") not in ("auto","en")
    if multilingual:
        from chatterbox.mtl_tts import ChatterboxMultilingualTTS as Model
    elif turbo:
        from chatterbox.tts_turbo import ChatterboxTurboTTS as Model
    else:
        from chatterbox.tts import ChatterboxTTS as Model

    chunks = list(passages(job["text"], 260))
    reference = job.get("voice_path")
    if not chunks:
        raise UserFacingError("Enter a script.")
    if job.get("voice", "default") != "default" and not reference:
        raise UserFacingError("The selected voice reference is missing.")
    if reference and turbo and sf.info(reference).duration <= 5:
        raise UserFacingError("Turbo needs a voice reference longer than five seconds.")
    progress(job, "Loading Chatterbox Turbo" if turbo else "Loading Chatterbox")
    model = Model.from_local(chatter_snapshot("multilingual" if multilingual else job["engine"], offline=not multilingual), job["device"])
    if turbo:
        for match in BRACKETS.finditer(job["text"]):
            ids = model.tokenizer.encode(match[0], add_special_tokens=False)
            if len(ids) != 1 or model.tokenizer.convert_ids_to_tokens(ids[0]) != match[0]:
                raise UserFacingError("The Turbo tokenizer is missing vocal cues. Repair the Turbo model installation.")
    torch.manual_seed(job["seed"])
    np.random.seed(job["seed"])
    random.seed(job["seed"])
    settings = {key: job[key] for key in ("temperature", "top_p", "repetition_penalty") if key in job}
    if multilingual:
        settings["language_id"] = job["speech_language"]
    if not turbo:
        settings.update({key: job[key] for key in ("min_p", "cfg_weight", "exaggeration") if key in job})
    with torch.inference_mode(), sf.SoundFile(job["output"], "w", model.sr, 1, subtype="PCM_16") as stream:
        if reference:
            model.prepare_conditionals(str(Path(reference)), job.get("exaggeration", .5) if not turbo else 0)
        for index, chunk in enumerate(chunks):
            progress(job, f"Synthesizing passage {index + 1} of {len(chunks)}")
            clip = model.generate(chunk, **settings).detach().cpu().numpy().reshape(-1)
            if not len(clip) or not np.isfinite(clip).all():
                raise UserFacingError("Chatterbox returned invalid audio. Try a shorter passage.")
            if index:
                stream.write(np.zeros(round(.18 * model.sr), dtype="float32"))
            stream.write(clip)


if __name__ == "__main__":
    run_job(render)
