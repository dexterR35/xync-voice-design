"""Convert a performance using the studio's isolated Applio installation."""
import os
import sys
import tempfile
from pathlib import Path

ENGINE = Path(__file__).resolve().parent
UPSTREAM = ENGINE / "upstream"
MODELS = ENGINE / "models"
sys.path.insert(0, str(ENGINE.parents[1]))
from engine_runtime import UserFacingError, run_job


def local_asset(name, suffix):
    if not isinstance(name, str) or Path(name).name != name or Path(name).suffix.lower() != suffix:
        raise UserFacingError(f"Choose a local {suffix} file by name.")
    file = (MODELS / name).resolve(strict=True)
    if file.parent != MODELS.resolve() or not file.is_file():
        raise UserFacingError("Selected file is outside the studio's model library.")
    return file


def convert(job):
    import soundfile as sf

    model = local_asset(job["model"], ".pth")
    index_name = job.get("index") or model.with_suffix(".index").name
    index = local_asset(index_name, ".index") if job.get("index") or (MODELS / index_name).exists() else None
    source = Path(job["input"]).resolve(strict=True)
    output = Path(job["output"])
    if not output.is_absolute() or output.suffix.lower() != ".wav":
        raise UserFacingError("Output must be an absolute WAV path.")
    pitch = int(job.get("pitch", 0))
    if not -24 <= pitch <= 24:
        raise UserFacingError("Pitch must be between -24 and 24 semitones.")
    if output.resolve() == source:
        raise UserFacingError("Choose an output path separate from the performance.")
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("GRADIO_ANALYTICS_ENABLED", "False")
    os.chdir(UPSTREAM)
    sys.path.insert(0, str(UPSTREAM))
    from core import import_voice_converter

    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        wav = Path(temp) / "conversion.wav"
        converter = import_voice_converter()
        if job.get("progress"):
            Path(job["progress"]).write_text("Converting the source performance", encoding="utf8")
        converter.convert_audio(
            audio_input_path=str(source),
            audio_output_path=str(wav),
            model_path=str(model),
            index_path=str(index) if index else "",
            pitch=pitch,
            sid=int(job.get("sid", 0)),
            index_rate=0.5 if index else 0,
            f0_method="rmvpe",
            embedder_model="contentvec",
            inference_engine="torch",
            export_format="WAV",
        )
        if not wav.exists() or sf.info(wav).frames < 1:
            raise RuntimeError("Applio did not produce audio for this performance.")
        os.replace(wav, output)


if __name__ == "__main__":
    run_job(convert, "applio")


