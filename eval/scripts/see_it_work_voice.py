"""Read the lines of the "See it work" page aloud: one MP3 per version of each file.

Runs after `see_it_work.py build`, in its own Python environment, because the site and the engine
don't need a voice:
    uv venv voice && uv pip install --python voice/bin/python kokoro-onnx soundfile
    voice/bin/python eval/scripts/see_it_work_voice.py --model model.onnx --voice af_heart.bin
Model and voice: huggingface.co/onnx-community/Kokoro-82M-v1.0-ONNX (Apache-2.0, runs on a CPU).
Needs ffmpeg. Each line is read on its own and the start of each one is saved with the text.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import soundfile as sf
from kokoro_onnx import Kokoro

ROOT = Path(__file__).resolve().parents[2]
PUBLIC = ROOT / "apps" / "web" / "public"
CONTENT = ROOT / "apps" / "web" / "src" / "content" / "see-it-work.json"
RATE = 24000
GAP = 0.32  # seconds between lines
SPEED = 1.1

# How to say marks a voice would otherwise skip or misread. The page shows the file's own text.
SAY = [
    ("•", "bullet, "),
    ("−", "dash, "),
    ("&", " and "),
    ("/", " slash "),
]


def words(part: dict[str, str]) -> str:
    if "say" in part:
        return part["say"] + "."
    t = part["text"]
    if re.fullmatch(r"\S+\.pdf", t) or "://" in t or re.fullmatch(r"\S+@\S+", t):
        t = t.replace("://", " colon slash slash ").replace(".", " dot ").replace("-", " dash ")
        return t.replace("/", " slash ").replace("_", " underscore ")
    if t.isupper() or sum(c.isupper() for c in t) > 0.6 * sum(c.isalpha() for c in t):
        t = re.sub(r"[A-Z]{4,}", lambda m: m[0].capitalize(), t)  # words in capitals, not letters
    t = re.sub(r"\b(\d{1,2}):00\b", r"\1", t)  # "2:00 pm" is said "two pm"
    for mark, said in SAY:
        t = t.replace(mark, said)
    return t


def read(job: tuple[str, str, int, list[dict[str, str]]]) -> tuple[str, str, int, np.ndarray]:
    slug, side, n, parts = job
    text = " ".join(words(p) for p in parts).strip()
    if re.search(r"\w$", text):
        text += "."
    pieces = []
    # long paragraphs are read sentence by sentence: the model rushes past about 400 sounds
    for s in re.split(r"(?<=[.;:!?])\s+(?=[A-Z0-9“])", text) if len(text) > 300 else [text]:
        audio, rate = VOICE.create(s, voice=STYLE, speed=SPEED, lang="en-us")
        assert rate == RATE
        pieces.append(audio)
    return slug, side, n, np.concatenate(pieces)


def start(model: str, style: str) -> None:
    global VOICE, STYLE
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    STYLE = np.fromfile(style, dtype=np.float32).reshape(-1, 1, 256)
    with tempfile.NamedTemporaryFile(suffix=".npz") as f:
        np.savez(f, voice=STYLE)
        f.flush()
        VOICE = Kokoro(model, f.name)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True)
    ap.add_argument("--voice", required=True)
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--only", action="append", help="read only this file (its slug), again")
    args = ap.parse_args()
    data = json.loads(CONTENT.read_text())
    files = [f for f in data["files"] if not args.only or f["slug"] in args.only]
    jobs = [
        (f["slug"], side, n, line["parts"])
        for f in files
        for side in ("before", "after")
        for n, line in enumerate(f[side]["lines"])
    ]
    with ProcessPoolExecutor(args.jobs, initializer=start, initargs=(args.model, args.voice)) as ex:
        clips = {(s, d, n): a for s, d, n, a in ex.map(read, jobs)}
    for f in files:
        for side in ("before", "after"):
            t, track = 0.0, []
            for n, line in enumerate(f[side]["lines"]):
                clip = clips[f["slug"], side, n]
                line["at"] = round(t, 2)
                track += [clip, np.zeros(int(GAP * RATE), dtype=np.float32)]
                t += len(clip) / RATE + int(GAP * RATE) / RATE
            out = PUBLIC / "see-it-work" / f["slug"] / f"{side}.mp3"
            with tempfile.NamedTemporaryFile(suffix=".wav") as wav:
                sf.write(wav.name, np.concatenate(track), RATE)
                subprocess.run(
                    ["ffmpeg", "-y", "-loglevel", "error", "-i", wav.name, "-af",
                     "loudnorm=I=-18:TP=-2", "-ar", str(RATE), "-ac", "1", "-b:a", "48k", str(out)],
                    check=True,
                )  # fmt: skip
            f[side]["audio"] = {
                "src": f"/see-it-work/{f['slug']}/{side}.mp3",
                "seconds": round(t, 1),
            }
            print(f["slug"], side, f"{t:.0f} s", f"{out.stat().st_size // 1024} KB")
    CONTENT.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
