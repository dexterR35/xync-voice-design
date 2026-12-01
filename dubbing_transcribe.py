"""Isolated multilingual Whisper transcription and speaker assignment."""
import json
import sys
from pathlib import Path

import numpy as np
import soundfile as sf
import torch
import whisper

from engine_runtime import cuda_retryable


def assign_speakers(audio, segments, count):
    if len(segments) < 2 or count == 1:
        return
    from resemblyzer import VoiceEncoder
    from sklearn.cluster import AgglomerativeClustering

    encoder = VoiceEncoder(device="cpu", verbose=False)
    features = []
    for segment in segments:
        start = int(segment["start"] * 16000)
        end = min(int(segment["end"] * 16000), start + 16000 * 8)
        clip = audio[start:end]
        if len(clip) < 16000:
            clip = np.pad(clip, (0, 16000 - len(clip)))
        features.append(encoder.embed_utterance(clip))
    if count:
        labels = AgglomerativeClustering(n_clusters=min(count, len(features)), linkage="average",
                                         metric="cosine").fit_predict(features)
    else:
        # Merge close speaker embeddings and expose the result for timeline correction.
        labels = AgglomerativeClustering(n_clusters=None, distance_threshold=.28, linkage="average",
                                         metric="cosine").fit_predict(features)
        if len(set(labels)) > 8:
            labels = AgglomerativeClustering(n_clusters=8, linkage="average", metric="cosine").fit_predict(features)
    first_heard = {}
    for segment, label in zip(segments, labels):
        segment["speaker"] = first_heard.setdefault(label, f"sp{len(first_heard) + 1}")


def main():
    torch.set_num_threads(min(6, torch.get_num_threads()))
    job = json.loads(Path(sys.argv[1]).read_text(encoding="utf8"))
    progress = Path(job["progress"])
    audio, rate = sf.read(job["audio"], dtype="float32")
    if rate != 16000 or audio.ndim != 1:
        raise ValueError("Transcription requires mono 16 kHz audio.")
    language = job["language"]
    if language != "auto" and language not in whisper.tokenizer.LANGUAGES:
        raise ValueError("This source language is unavailable in Whisper.")
    duration = len(audio) / rate
    for device in (["cuda", "cpu"] if torch.cuda.is_available() else ["cpu"]):
        progress.write_text(f"Transcribing on {device.upper()} · Whisper base", encoding="utf8")
        try:
            model = whisper.load_model("base", device=device, download_root=str(Path(__file__).parent / "engines/dubbing/models"))
            with torch.inference_mode():
                result = model.transcribe(audio, language=None if language == "auto" else language,
                                          fp16=device == "cuda", verbose=None, temperature=0,
                                          condition_on_previous_text=False, word_timestamps=True)
            break
        except RuntimeError as exc:
            if device != "cuda" or not cuda_retryable(exc):
                raise
        # CUDA exceptions can retain tensor references until outside the except block.
        model = None
        torch.cuda.empty_cache()
    segments = []
    for row in result["segments"]:
        start, end = max(0., round(float(row["start"]), 3)), min(duration, round(float(row["end"]), 3))
        text = row["text"].strip()
        if text and end - start >= .02:
            segments.append(dict(id=f"s{len(segments)+1}", start=start, end=end, speaker="sp1", text=text, translations={}))
    if segments and job["speakers"] != 1:
        progress.write_text("Estimating speaker labels", encoding="utf8")
        assign_speakers(audio, segments, job["speakers"])
    Path(job["result"]).write_text(json.dumps(dict(detected_language=result["language"], segments=segments,
                                                 transcription_device=device)), encoding="utf8")


if __name__ == "__main__":
    main()
