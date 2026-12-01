"""Shared input and failure contract for the studio's isolated render processes."""
import json
import os
import re
import sys
from pathlib import Path


CUDA_RETRY_EXIT = 75
TURBO_CUES = {
    "laugh", "chuckle", "gasp", "sigh", "shush", "groan", "cough", "whispering",
    "clear throat", "sniff", "angry", "fear", "surprised", "advertisement",
    "dramatic", "narration", "crying", "happy", "sarcastic",
}
FISH_CUES = {"screaming", "shouting", "whisper", "laughing", "short pause", "professional broadcast tone"}
BRACKETS = re.compile(r"\[([^\[\]\n]+)\]")
WORD = r"(?:[\u3400-\u9fff]|[^\s\[\u3400-\u9fff]+)"
# Bind a cue to the word it directs so a passage break cannot strand it.
PASSAGE_UNITS = re.compile(rf"(?:\[[^\]\n]+\]\s*)+{WORD}?|{WORD}|\[|\s+")


class UserFacingError(ValueError):
    """A studio-authored message suitable for the browser."""


def prepare_script(engine, text):
    if engine in {"applio", "enhance"}:
        return text
    # A pasted Markdown hard break following a cue is formatting, not spoken text.
    text = re.sub(r"(?<=\])\\[ \t]*(?=\r?\n|$)", "", text)

    def normalize(match):
        cue = " ".join(match[1].lower().split())
        if engine == "turbo":
            if cue not in TURBO_CUES:
                raise UserFacingError(f"Turbo does not recognize [{cue}]. Use Fish for free-form directions.")
            return f"[{cue}]"
        if engine == "fish":
            if cue in TURBO_CUES or cue in FISH_CUES:
                direction = {"whispering": "whisper", "laugh": "laughing"}.get(cue, cue)
                return f"[{direction}]"
            return match[0]
        if cue in TURBO_CUES or cue in FISH_CUES:
            raise UserFacingError(f"Choose Chatterbox Turbo or Fish Speech to render [{cue}].")
        return match[0]

    return BRACKETS.sub(normalize, text).strip()


def passages(text, limit, *, byte_limit=False):
    """Bound requests while keeping multiword cues together and preserving CJK spacing."""
    chunk = ""
    for token in PASSAGE_UNITS.findall(text):
        if token.isspace():
            chunk = chunk.rstrip() + " " if chunk else ""
            continue
        size = len(token.encode("utf8")) if byte_limit else len(token)
        if size > limit:
            raise UserFacingError("Break long uninterrupted words or directions into shorter phrases.")
        length = len(chunk.encode("utf8")) if byte_limit else len(chunk)
        if chunk.strip() and (length + size > limit or
                              (length >= limit // 2 and chunk.rstrip().endswith((".", "!", "?", "。", "！", "？")))):
            yield chunk.strip()
            chunk = ""
        chunk += token
    if chunk.strip():
        yield chunk.strip()


def progress(job, message):
    if job.get("progress"):
        Path(job["progress"]).write_text(message, encoding="utf8")


def cuda_retryable(exc):
    """Match driver and allocator failures, including errors wrapped by model libraries."""
    message = str(exc).lower()
    if type(exc).__name__ == "OutOfMemoryError" and "cpu" not in message:
        return True
    return any(fragment in message for fragment in (
        "cuda out of memory", "cuda error: out of memory", "cuda failed with error out of memory",
        "cuda_error_out_of_memory", "cublas_status_alloc_failed", "cudnn_status_alloc_failed",
        "no kernel image is available", "not compiled with cuda", "no nvidia driver",
        "cuda driver version is insufficient", "cuda is unavailable", "invalid device function",
        "cudnn_status_arch_mismatch", "cublas_status_arch_mismatch",
    ))


def run_job(render, engine=None):
    job = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8-sig"))
    if engine is not None:
        job["engine"] = engine
    device = job.get("device")
    if device is None:
        if engine == "kokoro":
            device = "cpu"
        else:
            import torch
            device = "cuda" if torch.cuda.is_available() and torch.cuda.device_count() else "cpu"
        job["device"] = device
    if device not in {"cpu", "cuda"}:
        raise UserFacingError("The render worker requires a resolved CPU or CUDA device.")
    if device == "cpu":
        # Some model packages choose their own accelerator at import time.
        os.environ["CUDA_VISIBLE_DEVICES"] = "-1"
    try:
        if device == "cuda":
            import torch
            if not torch.cuda.is_available() or torch.cuda.device_count() < 1:
                raise RuntimeError("CUDA is unavailable in this engine's PyTorch runtime.")
        job["text"] = prepare_script(job["engine"], job.get("text", ""))
        render(job)
    except UserFacingError as exc:
        if job.get("error_file"):
            Path(job["error_file"]).write_text(str(exc)[:400], encoding="utf8")
        raise
    except Exception as exc:
        if device == "cuda" and cuda_retryable(exc):
            print(str(exc), file=sys.stderr, flush=True)
            raise SystemExit(CUDA_RETRY_EXIT) from None
        raise
