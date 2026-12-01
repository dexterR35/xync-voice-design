"""Translate individual timed captions with the official Argos language packages."""
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import sys
import tempfile
from urllib.request import Request, urlopen
from zipfile import ZipFile

from studio_setup import ROOT, setup_lock, verified_download

DATA = ROOT / ".studio-tools/argos"
INDEX = "https://raw.githubusercontent.com/argosopentech/argospm-index/ff90de60728f7c1338ff6b75974e4c89b2442d22/index.json"
INDEX_SHA256 = "a65ae909a97ddc89a01cbf0596932dc6415df9815a11d85fe8240b367926b7b0"


def code(value):
    lower = value.lower()
    aliases = {"zh-tw": "zt", "zh-hk": "zt", "zh-hant": "zt", "pt-br": "pb",
               "cmn": "zh", "no": "nb", "fil": "tl"}
    return aliases.get(lower, lower.split("-")[0])


def route(source, target, packages):
    if source == "auto":
        raise ValueError("Select a source language or transcribe the recording before translating with Argos.")
    if source == target:
        return []
    if (source, target) in packages:
        return [packages[source, target]]
    if (source, "en") in packages and ("en", target) in packages:
        return [packages[source, "en"], packages["en", target]]
    raise ValueError(f"Argos has no language package or English pivot for {source} → {target}. Choose Qwen or enter the translation.")


def install(pkg, progress):
    from argostranslate.package import Package

    pair = pkg["from_code"] + "-" + pkg["to_code"]
    dest = DATA/"models"/(pair + "-" + pkg["package_version"])
    if dest.is_dir():
        return Package(dest)
    url = next((u for u in pkg["links"] if re.fullmatch(r"https://argos-net\.com/v1/[\w.-]+\.argosmodel", u)), None)
    if not url:
        raise ValueError(f"Argos has no official HTTPS package for {pair}. Choose Qwen or enter the translation.")
    progress.write_text("Downloading Argos " + pair, encoding="utf8")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as temp:
        archive = Path(temp)/"package.zip"
        request = Request(url, headers={"User-Agent": "Xync-Voice-Design/1.0"})
        with urlopen(request, timeout=120) as source, archive.open("wb") as out:
            while block := source.read(1024**2):
                out.write(block)
                if out.tell() > 1024**3:
                    raise ValueError("The Argos package exceeds the model download limit.")
        stage = Path(temp)/"model-data"
        stage.mkdir()
        with ZipFile(archive) as bundle:
            marker, = [member for member in bundle.namelist() if member.endswith("/model/model.bin")]
            prefix = marker.removesuffix("model/model.bin")
            total = 0
            for member in bundle.infolist():
                if not member.filename.startswith(prefix):
                    continue
                name = member.filename[len(prefix):]
                if name not in {"metadata.json", "sentencepiece.model", "bpe.model"} and not re.fullmatch(r"model/[\w-]+(?:\.[\w-]+)+", name):
                    continue
                total += member.file_size
                if total > 2*1024**3:
                    raise ValueError("The unpacked Argos model exceeds the installation limit.")
                file = stage/PurePosixPath(name)
                file.parent.mkdir(exist_ok=True)
                with bundle.open(member) as source, file.open("wb") as out:
                    shutil.copyfileobj(source, out)
        candidate = Package(stage)
        if (candidate.from_code, candidate.to_code) != (pkg["from_code"], pkg["to_code"]) or not hasattr(candidate,"tokenizer"):
            raise ValueError("The downloaded Argos language package is incomplete. Retry or choose Qwen.")
        stage.rename(dest)
    return Package(dest)


def run(spec):
    import ctranslate2

    os.environ.update(XDG_DATA_HOME=str(DATA/"data"), XDG_CONFIG_HOME=str(DATA/"config"),
                      XDG_CACHE_HOME=str(DATA/"cache"), ARGOS_PACKAGES_DIR=str(DATA/"models"))
    DATA.mkdir(parents=True, exist_ok=True)
    progress = Path(spec["progress"])
    index = DATA/("index-" + INDEX_SHA256[:12] + ".json")
    with setup_lock("argos-packages"):
        try:
            if not index.is_file():
                verified_download(INDEX, index, INDEX_SHA256)
            packages = {(p["from_code"], p["to_code"]): p for p in json.loads(index.read_text(encoding="utf8"))
                        if p.get("type","translate") == "translate" and p.get("from_code") and p.get("to_code")}
            plan = route(code(spec["source"]), code(spec["target"]), packages)
            models = [(pkg, ctranslate2.Translator(str(pkg.package_path/"model"), device="cpu", compute_type="int8",
                       intra_threads=min(8, os.cpu_count() or 2))) for pkg in (install(p, progress) for p in plan)]
        except OSError as exc:
            raise ValueError("Argos could not download or open its language package. Check the host connection and disk space, then retry.") from exc
    rows = spec["rows"]
    for i, row in enumerate(rows, 1):
        progress.write_text(f"Argos · translating line {i} of {len(rows)}", encoding="utf8")
        text = row["text"]
        for pkg, engine in models:
            # Timed cues are already segmented. Split long manually edited cues so
            # CTranslate2's input limit never silently truncates dialogue.
            tokens = pkg.tokenizer.encode(text)
            chunks = [tokens[j:j+180] for j in range(0, len(tokens), 180)]
            results = engine.translate_batch(chunks, target_prefix=[[pkg.target_prefix]]*len(chunks) if pkg.target_prefix else None,
                                             replace_unknowns=True, beam_size=4, length_penalty=.2, max_decoding_length=512)
            text = " ".join(pkg.tokenizer.decode(r.hypotheses[0]).removeprefix(pkg.target_prefix).strip() for r in results).strip()
        if not 1 <= len(text) <= 5000:
            raise ValueError("Argos returned an empty or oversized translation. Shorten this cue or enter the translation.")
        output = Path(row["output"])
        pending = output.with_suffix(".tmp")
        pending.write_text(text, encoding="utf8")
        pending.replace(output)


if __name__ == "__main__":
    spec = json.loads(Path(sys.argv[1]).read_text(encoding="utf8"))
    try:
        run(spec)
    except ValueError as exc:
        Path(spec["error"]).write_text(str(exc), encoding="utf8")
        raise
