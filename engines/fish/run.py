"""Render one S2 Pro take locally with the upstream inference engine."""
import ctypes
from functools import partial
import os
import sys
import threading
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
sys.path.insert(0, str(ROOT.parents[1]))
from engine_runtime import UserFacingError, CUDA_RETRY_EXIT, cuda_retryable, passages, progress, run_job

sys.path.insert(0, str(SRC))
os.environ["HF_HUB_OFFLINE"] = "1"


def check_host_memory(weights):
    # Upstream initializes the semantic model in float32, even when final weights are bf16.
    # Leave room for the codec, its 32K masks, and decoding activations during a CPU render.
    if os.name != "nt":
        return

    class MemoryStatus(ctypes.Structure):
        _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32)] + [
            (field, ctypes.c_uint64) for field in (
                "total_phys", "avail_phys", "total_page", "avail_page", "total_virtual", "avail_virtual", "extended"
            )
        ]
    status = MemoryStatus()
    status.length = ctypes.sizeof(status)
    required = 2 * sum(p.stat().st_size for p in weights.glob("*.safetensors")) + 8 * 2**30
    if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)) and status.avail_phys < required:
        raise UserFacingError(
            f"Fish S2 Pro needs about {required / 2**30:.0f} GiB of available system RAM "
            f"to load its local weights. {status.avail_phys / 2**30:.1f} GiB is available."
        )


def run(job):
    import numpy as np
    import soundfile as sf
    import torch

    os.chdir(SRC)
    from fish_speech.inference_engine import TTSInferenceEngine
    from fish_speech.models.dac.inference import load_model
    from fish_speech.models.text2semantic import inference as semantic
    from fish_speech.utils.schema import ServeReferenceAudio, ServeTTSRequest

    weights = ROOT / "weights"
    chunks = list(passages(job["text"], 220))
    check_host_memory(weights)
    device = job["device"]
    dtype = torch.float32
    if device == "cuda":
        dtype = torch.bfloat16 if torch.cuda.is_bf16_supported(including_emulation=False) else torch.float16

    def failed_worker(args):
        # The upstream main thread waits for initialization even if its worker has failed.
        traceback.print_exception(args.exc_type, args.exc_value, args.exc_traceback, file=sys.stderr)
        sys.stderr.flush()
        os._exit(CUDA_RETRY_EXIT if device == "cuda" and cuda_retryable(args.exc_value) else 1)

    # Limit the attention cache to the studio's short, chunked requests.
    semantic.DualARTransformer.from_pretrained = staticmethod(
        partial(semantic.DualARTransformer.from_pretrained, max_length=4096)
    )
    threading.excepthook = failed_worker
    progress(job, "Loading Fish S2 Pro")
    queue = semantic.launch_thread_safe_queue(weights, device, dtype, compile=False)
    progress(job, "Loading the audio codec")
    decoder = load_model("modded_dac_vq", weights / "codec.pth", "cpu")
    # Every codec Transformer registers the same immutable triangular mask.
    masks = {}
    owners = []
    for module in decoder.modules():
        mask = module._buffers.get("causal_mask")
        if mask is not None and mask.dtype == torch.bool:
            shape = tuple(mask.shape)
            masks.setdefault(shape, mask)
            owners.append((module, shape))
            module.causal_mask = None
    decoder.to(device)
    masks = {shape: mask.to(device) for shape, mask in masks.items()}
    for module, shape in owners:
        module.causal_mask = masks[shape]
    engine = TTSInferenceEngine(llama_queue=queue, decoder_model=decoder, compile=False, precision=dtype)
    refs = []
    if job.get("voice_path"):
        refs.append(ServeReferenceAudio(audio=Path(job["voice_path"]).read_bytes(), text=job["transcript"]))
    with sf.SoundFile(job["output"], "w", decoder.sample_rate, 1, subtype="PCM_16") as stream:
        for index, text in enumerate(chunks):
            progress(job, f"Fish Speech · passage {index+1} of {len(chunks)}")
            request = ServeTTSRequest(
                text=text, references=refs, temperature=job.get("temperature", .8), top_p=job.get("top_p", .8),
                repetition_penalty=job.get("repetition_penalty", 1.1), seed=(job.get("seed", 0) + index) % (2**31),
                chunk_length=200, use_memory_cache="on",
            )
            for result in engine.inference(request):
                if result.code == "error":
                    raise result.error
                if result.code == "final":
                    rate, audio = result.audio
                    if rate != stream.samplerate or not len(audio) or not np.isfinite(audio).all():
                        raise UserFacingError("Fish returned invalid audio. Try a shorter passage.")
                    if index:
                        stream.write(np.zeros(round(rate * .15), dtype="float32"))
                    stream.write(audio)
                    break
            else:
                raise RuntimeError("Fish returned no recording")


if __name__ == "__main__":
    run_job(run, "fish")

