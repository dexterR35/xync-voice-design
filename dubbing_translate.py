"""Translate timed dialogue in small ordered batches with the studio's local Ollama model."""
import json
import sys
from pathlib import Path

import local_assistant


def translate(batch, spec):
    system = (f"Translate each dialogue line from {spec['source']} to {spec['target']}. "
              "Produce natural spoken dialogue that fits the original running time. Preserve names, "
              "meaning, speaker and line order. Output one translated string per input, in the translations array.")
    if spec["tone"]:
        system += "\nRequested delivery: " + spec["tone"]
    payload = {"model": local_assistant.MODEL, "keep_alive": 0, "think": False, "stream": False,
               "options": {"num_ctx": 8192, "num_predict": 3072, "temperature": .15},
               "format": {"type": "object", "required": ["translations"], "properties": {"translations": {
                   "type": "array", "minItems": len(batch), "maxItems": len(batch), "items": {"type": "string"}}}},
               "messages": [{"role": "system", "content": system}, {"role": "user", "content": json.dumps(
                   [{k: row[k] for k in ("speaker", "text", "seconds")} for row in batch], ensure_ascii=False)}]}
    if spec.get("cpu_retry"):
        payload["options"]["num_gpu"] = 0
    def mark_retry():
        spec["cpu_retry"] = True
        Path(spec["progress"]).write_text("Retrying Qwen translation on CPU", encoding="utf8")
    answer = local_assistant.chat(payload, 900, mark_retry)
    parsed = json.loads(answer["message"]["content"])
    result = parsed.get("translations")
    if not isinstance(result, list) or len(result) != len(batch) or any(
            not isinstance(t, str) or not 1 <= len(t.strip()) <= 5000 for t in result):
        # Retry mismatched batches line by line; never shift one speaker's words into another cue.
        if len(batch) > 1:
            return [translate([row], spec)[0] for row in batch]
        raise RuntimeError("The translator returned an incomplete line. Retry translation or edit the line.")
    return [t.strip() for t in result]


def main():
    spec = json.loads(Path(sys.argv[1]).read_text(encoding="utf8"))
    local_assistant.prepare()
    rows = spec["rows"]
    i = 0
    while i < len(rows):
        batch = [rows[i]]
        total = len(rows[i]["text"])
        while i + len(batch) < len(rows) and len(batch) < 6:
            row = rows[i + len(batch)]
            if total + len(row["text"]) > 2800:
                break
            total += len(row["text"])
            batch.append(row)
        Path(spec["progress"]).write_text(f"Translating lines {i+1}–{i+len(batch)} of {len(rows)}", encoding="utf8")
        for row, text in zip(batch, translate(batch, spec), strict=True):
            result = Path(row["output"])
            temp = result.with_suffix(".tmp")
            temp.write_text(text, encoding="utf8")
            temp.replace(result)
        i += len(batch)


if __name__ == "__main__":
    main()
