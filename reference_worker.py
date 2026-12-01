"""Apply a recorded voice design to the finished Kokoro performance."""
from pathlib import Path
from engine_runtime import progress, run_job
from studio_setup import chatter_snapshot

def convert(job):
    import numpy as np
    import soundfile as sf
    import torch
    from chatterbox.vc import ChatterboxVC

    model = ChatterboxVC.from_local(chatter_snapshot("chatterbox", offline=True), job["device"])
    progress(job, "Applying the reference timbre to Kokoro speech")
    with torch.inference_mode(), sf.SoundFile(job["source_audio"]) as source, sf.SoundFile(
        job["output"], "w", model.sr, 1, subtype="PCM_16"
    ) as output:
        model.set_target_voice(job["voice_path"])
        segment = Path(job["source_audio"]).with_name("segment.wav")
        while source.tell() < len(source):
            start = source.tell()
            remaining = len(source) - start
            frames = remaining if remaining <= source.samplerate * 16 else source.samplerate * 15
            audio = source.read(frames, dtype="float32")
            if source.tell() < len(source):
                # Split near the quietest 20 ms in the last two seconds.
                window = source.samplerate // 50
                tail = audio[-window*100:].reshape(100, window)
                cut = len(audio) - tail.size + (np.mean(tail**2, axis=1).argmin()+1)*window
                audio = audio[:cut]
                source.seek(start + int(cut))
            sf.write(segment, audio, source.samplerate)
            clip = model.generate(str(segment)).reshape(-1).cpu().numpy()
            if not len(clip) or not np.isfinite(clip).all():
                raise ValueError("Reference conversion returned invalid audio.")
            output.write(clip)

if __name__ == "__main__":
    run_job(convert)
