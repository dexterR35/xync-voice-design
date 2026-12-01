"""Local, bounded media import, pitch-preserving dialogue fitting and muxing."""
import json
import math
import os
from functools import lru_cache
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
import zipfile

from studio_setup import ROOT, setup_lock, verified_download

MAX_DURATION = 1800
RATE = 24000
FORMATS = "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,wav,flac,mp3,ogg,aac,aiff,avi"
SAFE_INPUT = ["-protocol_whitelist", "file", "-format_whitelist", FORMATS]
MIME = {".mp4": "video/mp4", ".mov": "video/quicktime", ".m4v": "video/mp4", ".webm": "video/webm",
        ".mkv": "video/x-matroska", ".avi": "video/x-msvideo", ".mp3": "audio/mpeg", ".wav": "audio/wav",
        ".flac": "audio/flac", ".m4a": "audio/mp4", ".ogg": "audio/ogg", ".opus": "audio/ogg",
        ".aac": "audio/aac", ".aiff": "audio/aiff", ".aif": "audio/aiff"}


@lru_cache(maxsize=2)
def tool(name):
    if name not in {"ffmpeg", "ffprobe"}:
        raise ValueError("Unknown media tool.")
    found = shutil.which(name)
    if found:
        version = subprocess.run([found, "-version"], stdin=subprocess.DEVNULL, capture_output=True, timeout=10,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout[:200]
        major = re.search(rb"version n?(\d+)\.", version)
        if major and int(major[1]) >= 6:
            return found
    tools_dir = ROOT / ".studio-tools"
    target = tools_dir / "ffmpeg-9.1" / (name + ".exe")
    with setup_lock("dubbing-media"):
        if not target.is_file():
            tools_dir.mkdir(exist_ok=True)
            with tempfile.TemporaryDirectory(dir=tools_dir) as stage:
                archive = Path(stage) / "ffmpeg.zip"
                verified_download("https://github.com/GyanD/codexffmpeg/releases/download/9.1/ffmpeg-9.1-essentials_build.zip",
                                  archive, "b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd")
                target.parent.mkdir(exist_ok=True)
                with zipfile.ZipFile(archive) as bundle:
                    for binary in ("ffprobe.exe", "ffmpeg.exe"):
                        item = next(path for path in bundle.namelist() if path.endswith("/bin/" + binary))
                        temp = Path(stage) / binary
                        with bundle.open(item) as src, temp.open("wb") as dest:
                            shutil.copyfileobj(src, dest)
                        temp.replace(target.parent / binary)
    return str(target)


def execute(args, check=None, timeout=300):
    # No shell or interactive stdin. Keep the subprocess independently cancellable.
    env = {k: v for k, v in os.environ.items() if k != "STUDIO_PASSWORD"}
    proc = subprocess.Popen(list(map(str, args)), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    start = time.monotonic()
    try:
        while True:
            if check:
                check()
            if time.monotonic() - start > timeout:
                raise RuntimeError("The local media operation exceeded its time limit.")
            try:
                output, error = proc.communicate(timeout=.4)
                break
            except subprocess.TimeoutExpired:
                continue
        if proc.returncode:
            import logging
            logging.error("Media worker failed (%s): %s", Path(args[0]).name, error[-1300:].decode("utf8", "replace"))
            raise RuntimeError("The local media worker could not process this file. Check the host log.")
        return output
    finally:
        if proc.poll() is None:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True,
                               creationflags=subprocess.CREATE_NO_WINDOW)
            proc.kill()
            proc.communicate()


def ffmpeg():
    return [tool("ffmpeg"), "-nostdin", "-hide_banner", "-loglevel", "error", "-y"]


def import_media(source, audio):
    import soundfile as sf
    info = json.loads(execute([tool("ffprobe"), "-v", "error", *SAFE_INPUT, "-show_entries",
        "stream=codec_type,codec_name,width,height:stream_disposition=attached_pic:format=duration",
        "-of", "json", source], timeout=30))
    streams = info.get("streams", [])
    if not any(s.get("codec_type") == "audio" for s in streams):
        raise ValueError("Choose media containing an audio track.")
    videos = [s for s in streams if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")]
    if any(s.get("width", 0) * s.get("height", 0) > 4096 * 2160 for s in videos):
        raise ValueError("Use video at 4K resolution or below.")
    duration = float(info.get("format", {}).get("duration", 0))
    if not math.isfinite(duration) or duration > MAX_DURATION:
        raise ValueError("Choose a recording up to 30 minutes long.")
    execute([*ffmpeg(), *SAFE_INPUT, "-i", source, "-map", "0:a:0", "-vn", "-ac", "1", "-ar", "16000",
             "-af", "aresample=async=1:first_pts=0", "-t", str(MAX_DURATION + .2), "-c:a", "pcm_s16le", audio])
    length = sf.info(audio).duration
    if not 0 < length <= MAX_DURATION:
        raise ValueError("The audio must contain up to 30 minutes of samples.")
    return round(max(duration, length), 3), (videos[0]["codec_name"] if videos else "")


def import_bed(source, output):
    import soundfile as sf
    execute([*ffmpeg(), *SAFE_INPUT, "-i", source, "-map", "0:a:0", "-vn", "-sn", "-dn",
             "-ac", "2", "-ar", "48000", "-c:a", "flac", "-sample_fmt", "s32", "-bits_per_raw_sample", "24",
             "-t", str(MAX_DURATION + .2), "-map_metadata", "-1", output])
    if not 0 < sf.info(output).duration <= MAX_DURATION:
        raise ValueError("Choose a music and effects track up to 30 minutes long.")


def srt(segments, language=None):
    def stamp(seconds):
        ms = round(seconds * 1000)
        return f"{ms//3600000:02}:{ms//60000%60:02}:{ms//1000%60:02},{ms%1000:03}"
    lines = []
    for segment in sorted(segments, key=lambda s: s["start"]):
        text = segment["translations"].get(language, "") if language else segment["text"]
        if text:
            lines.append(f"{len(lines)+1}\n{stamp(segment['start'])} --> {stamp(segment['end'])}\n{text.strip()}\n")
    return "\n".join(lines)


def place(dialogue, take, segment, timing, temp, check):
    import numpy as np
    import soundfile as sf
    duration = segment["end"] - segment["start"]
    factor = sf.info(take).duration / duration
    if timing == "natural":
        factor = max(1., factor)
    # Chain factors inside FFmpeg's high-quality range; preserve pitch at all speeds.
    stages = max(1, math.ceil(abs(math.log2(factor))))
    chain = [f"atempo={factor**(1/stages):.9f}"] * stages
    chain += [f"atrim=duration={duration:.6f}"]
    execute([*ffmpeg(), "-i", take, "-af", ",".join(chain), "-ar", str(RATE), "-ac", "1",
             "-c:a", "pcm_f32le", temp], check)
    clip, _ = sf.read(temp, dtype="float32")
    pos = round(segment["start"] * RATE)
    clip = clip[:min(round(duration * RATE), len(dialogue) - pos)]
    if not len(clip):
        raise ValueError("A timed clip has no playable samples. Increase its duration.")
    fade = min(round(.005 * RATE), len(clip)//2)
    if fade:
        ramp = np.linspace(0., 1., fade, dtype="float32")
        clip[:fade] *= ramp
        clip[-fade:] *= ramp[::-1]
    dialogue.seek(pos)
    previous = dialogue.read(len(clip), dtype="float32")
    dialogue.seek(pos)
    dialogue.write(previous + clip)


def assemble(project, target, source, takes, output, check):
    import numpy as np
    import soundfile as sf
    output.mkdir(exist_ok=True, parents=True)
    speech = output / "dialogue.wav"
    frames = round(project["duration"] * RATE)
    with sf.SoundFile(speech, "w+", samplerate=RATE, channels=1, subtype="FLOAT") as mix:
        zeros = np.zeros(65536, dtype="float32")
        for start in range(0, frames, len(zeros)):
            mix.write(zeros[:min(len(zeros), frames-start)])
        temp = output / "fit.wav"
        for segment, path in zip(project["segments"], takes, strict=True):
            check()
            place(mix, path, segment, project["timing"], temp, check)
        temp.unlink(missing_ok=True)
    wav = output / "audio.wav"
    args = [*ffmpeg(), "-i", speech]
    limiter = "alimiter=limit=0.98:level=0:latency=1"
    bed = source.parent / project["bed_file"] if project.get("has_bed") else source
    level = project.get("bed_mix", 1.) if project.get("has_bed") else project["original_mix"]
    if level:
        args += [*SAFE_INPUT, "-i", bed, "-filter_complex",
                 f"[1:a:0]aresample=48000,volume={level:.4f}[bed];[0:a]aformat=sample_rates=48000:channel_layouts=stereo[voice];[voice][bed]amix=inputs=2:duration=first:normalize=0,{limiter}[out]",
                 "-map", "[out]"]
    else:
        args += ["-af", limiter]
    execute([*args, "-ar", "48000" if level else str(RATE), "-c:a", "pcm_s24le" if level else "pcm_s16le", wav], check)
    speech.unlink()
    (output / "captions.srt").write_text(srt(project["segments"], target), encoding="utf8")
    if project["has_video"]:
        video = ["-c:v", "copy"] if project["video_codec"] in {"h264", "hevc", "av1", "mpeg4"} else [
            "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast"]
        execute([*ffmpeg(), *SAFE_INPUT, "-i", source, "-i", wav, "-map", "0:V:0", "-map", "1:a:0",
                 "-map_metadata", "-1", "-map_chapters", "-1", *video, "-c:a", "aac", "-b:a", "192k", "-movflags",
                 "+faststart", "-t", str(project["duration"]), output / "video.mp4"], check, timeout=3600)

def narrate_video(source, narration, output):
    """Export the full visual and narration, holding the last frame for longer reads."""
    info = json.loads(execute([tool("ffprobe"), "-v", "error", *SAFE_INPUT, "-select_streams", "V:0",
                               "-show_entries", "stream=width,height,duration:format=duration", "-of", "json", source]))
    streams = info.get("streams", [])
    if not streams or streams[0]["width"] * streams[0]["height"] > 4096 * 2160:
        raise ValueError("Choose a video up to 4K resolution.")
    raw_duration = streams[0].get("duration")
    if raw_duration in (None, "N/A"):
        raw_duration = info["format"]["duration"]
    video_duration = float(raw_duration)
    audio_duration = float(execute([tool("ffprobe"), "-v", "error", *SAFE_INPUT, "-show_entries",
                                   "format=duration", "-of", "default=nw=1:nk=1", narration]))
    duration = max(video_duration, audio_duration)
    if not 0 < video_duration <= MAX_DURATION or not 0 < audio_duration <= MAX_DURATION:
        raise ValueError("Choose a video and narration up to 30 minutes long.")
    video_filter = "setpts=PTS-STARTPTS,pad=ceil(iw/2)*2:ceil(ih/2)*2"
    if audio_duration > video_duration:
        video_filter += f",tpad=stop_mode=clone:stop_duration={audio_duration-video_duration:.6f}"
    execute([*ffmpeg(), *SAFE_INPUT, "-i", source, *SAFE_INPUT, "-i", narration,
             "-map", "0:V:0", "-map", "1:a:0", "-map_metadata", "-1", "-map_chapters", "-1",
             "-vf", video_filter, "-af", "apad", "-t", str(duration), "-c:v", "libx264",
             "-pix_fmt", "yuv420p", "-preset", "veryfast", "-c:a", "aac", "-b:a", "192k",
             "-movflags", "+faststart", output], timeout=3600)

