"""Render one episode script to an MP3 with two Kokoro voices, pauses, chapter chimes and ID3 chapters.

Usage:
    python tools/render.py SCRIPT MODEL_DIR OUT_DIR          # real voices (needs kokoro-onnx + ffmpeg)
    python tools/render.py SCRIPT - OUT_DIR --dry-run        # silent stand-in voices, for testing timing

The script starts with header lines:  #! id: ep01   #! version: 2   #! title: ...   #! cohost: Nell
Writes OUT_DIR/<id>-v<version>.mp3 plus <id>-v<version>.chapters.json, .transcript.txt and
.segments.tsv (per-chunk timing, used to spot chunks that came out truncated or garbled).
"""
import json
import os
import re
import subprocess
import sys
import wave

import numpy as np

SR = 24000
TITLE = "The Recovery Room"
META = {}

VOICES = {
    # speaker tag: (preferred voices in order, language)
    "N": (["af_heart", "af_bella", "af_sarah"], "en-us"),
    "M": (["bf_emma", "bf_isabella", "af_nicole"], "en-gb"),
}
SPEED = {"N": 1.0, "M": 1.0}

GAP_SENTENCE = 0.28   # between chunks of one line
GAP_SAME = 0.55       # between lines, same speaker
GAP_SWITCH = 0.75     # between lines, speaker changes
LEAD_IN = 0.8


def parse(path):
    items = []
    with open(path, encoding="utf-8") as f:
        for n, raw in enumerate(f, 1):
            line = raw.strip()
            if line.startswith("#!"):
                k, _, v = line[2:].partition(":")
                META[k.strip()] = v.strip()
                continue
            if not line or line.startswith("#"):
                continue
            if line.startswith("=="):
                items.append(("chapter", line[2:].strip()))
            elif line.startswith("~"):
                items.append(("pause", float(line[1:].strip())))
            elif re.match(r"^[NM]:", line):
                items.append(("say", line[0], line[2:].strip()))
            else:
                sys.exit(f"script line {n} not understood: {line[:60]}")
    return items


def chunks(text, limit=320):
    """Split a line into sentence groups short enough for one synthesis call."""
    parts = re.split(r"(?<=[.!?])\s+", text)
    out, cur = [], ""
    for p in parts:
        if cur and len(cur) + 1 + len(p) > limit:
            out.append(cur)
            cur = p
        else:
            cur = (cur + " " + p).strip()
    if cur:
        out.append(cur)
    return out


def silence(sec):
    return np.zeros(int(round(sec * SR)), dtype=np.float32)


def chime():
    """Two soft monitor-style beeps."""
    def beep(freq, dur):
        t = np.arange(int(dur * SR)) / SR
        env = np.minimum(1, t / 0.01) * np.exp(-t * 9)
        return (0.16 * np.sin(2 * np.pi * freq * t) * env).astype(np.float32)
    return np.concatenate([beep(880, 0.32), silence(0.09), beep(1175, 0.45)])


class Voices:
    def __init__(self, model_dir, dry):
        self.dry = dry
        self.pick = {}
        if dry:
            self.pick = {k: v[0][0] for k, v in VOICES.items()}
            return
        from kokoro_onnx import Kokoro
        self.k = Kokoro(os.path.join(model_dir, "kokoro-v1.0.onnx"), os.path.join(model_dir, "voices-v1.0.bin"))
        have = set(self.k.get_voices())
        for tag, (prefs, _lang) in VOICES.items():
            choice = next((v for v in prefs if v in have), None)
            if not choice:
                sys.exit(f"none of {prefs} available; have {sorted(have)}")
            self.pick[tag] = choice
        print("voices:", self.pick, flush=True)

    def say(self, tag, text):
        if self.dry:
            words = len(text.split())
            return silence(words / 2.6)
        audio, sr = self.k.create(text, voice=self.pick[tag], speed=SPEED[tag], lang=VOICES[tag][1])
        audio = np.asarray(audio, dtype=np.float32)
        if sr != SR:
            sys.exit(f"unexpected sample rate {sr}")
        # trim leading/trailing near-silence so our own gaps control the pacing
        idx = np.where(np.abs(audio) > 0.01)[0]
        if len(idx):
            audio = audio[max(0, idx[0] - 240): idx[-1] + 480]
        return audio


def fmt(sec):
    m, s = divmod(int(sec), 60)
    return f"{m}:{s:02d}"


def main():
    script, model_dir, out_dir = sys.argv[1:4]
    dry = "--dry-run" in sys.argv
    os.makedirs(out_dir, exist_ok=True)
    items = parse(script)
    voices = Voices(model_dir, dry)

    pieces = [silence(LEAD_IN)]
    t = LEAD_IN
    chapters = []           # (start_sec, title)
    rows = []               # timing log per chunk
    transcript = []
    last_speaker = None
    names = {"N": "Narrator", "M": META.get("cohost", "Nell")}
    stem = f"{META['id']}-v{META.get('version', '1')}"

    def add(a):
        nonlocal t
        pieces.append(a)
        t += len(a) / SR

    for it in items:
        if it[0] == "chapter":
            if chapters:
                add(silence(1.0))
            chapters.append((t, it[1]))
            add(chime())
            add(silence(0.7))
            transcript.append(f"\n[{fmt(t)}] {it[1]}\n")
            last_speaker = None
        elif it[0] == "pause":
            add(silence(it[1]))
        else:
            _, tag, text = it
            if last_speaker is not None:
                add(silence(GAP_SAME if tag == last_speaker else GAP_SWITCH))
            for i, c in enumerate(chunks(text)):
                if i:
                    add(silence(GAP_SENTENCE))
                start = t
                a = voices.say(tag, c)
                add(a)
                dur = len(a) / SR
                words = len(c.split())
                rows.append((start, dur, words, words / dur if dur else 0, tag, c))
            transcript.append(f"{names[tag]}: {text}")
            last_speaker = tag
            print(f"{fmt(t)}  {names[tag]}: {text[:70]}", flush=True)
    add(silence(1.5))

    audio = np.concatenate(pieces)
    peak = float(np.max(np.abs(audio))) or 1.0
    pcm = (np.clip(audio / peak * 0.89, -1, 1) * 32767).astype(np.int16)
    wav_path = os.path.join(out_dir, "podcast.wav")
    with wave.open(wav_path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    total = len(audio) / SR

    meta = os.path.join(out_dir, "chapters.ffmeta")
    with open(meta, "w", encoding="utf-8") as f:
        f.write(";FFMETADATA1\n")
        f.write(f"title={META.get('title', TITLE)}\nartist=The Recovery Room\nalbum=APA! clinic study\ngenre=Podcast\n")
        for i, (start, name) in enumerate(chapters):
            end = chapters[i + 1][0] if i + 1 < len(chapters) else total
            f.write(f"\n[CHAPTER]\nTIMEBASE=1/1000\nSTART={int(start * 1000)}\nEND={int(end * 1000)}\ntitle={name}\n")

    with open(os.path.join(out_dir, stem + ".chapters.json"), "w", encoding="utf-8") as f:
        json.dump({"duration": round(total, 1), "chapters": [{"start": round(a, 1), "title": n} for a, n in chapters]}, f, indent=1)
    with open(os.path.join(out_dir, stem + ".transcript.txt"), "w", encoding="utf-8") as f:
        f.write(META.get("title", TITLE) + "\n" + "\n".join(transcript) + "\n")
    with open(os.path.join(out_dir, stem + ".segments.tsv"), "w", encoding="utf-8") as f:
        f.write("start\tseconds\twords\twords_per_sec\tspeaker\ttext\n")
        for r in rows:
            f.write(f"{r[0]:.1f}\t{r[1]:.2f}\t{r[2]}\t{r[3]:.2f}\t{r[4]}\t{r[5]}\n")

    mp3 = os.path.join(out_dir, stem + ".mp3")
    subprocess.run([
        "ffmpeg", "-y", "-loglevel", "error",
        "-i", wav_path, "-i", meta,
        "-map", "0:a", "-map_metadata", "1", "-map_chapters", "1",
        "-af", "highpass=f=70,loudnorm=I=-16:TP=-1.5:LRA=9",
        "-ar", "44100", "-ac", "1", "-c:a", "libmp3lame", "-b:a", "64k",
        "-id3v2_version", "3", mp3,
    ], check=True)
    os.remove(wav_path)
    os.remove(meta)
    print(f"done: {fmt(total)} total, {len(chapters)} chapters, {len(rows)} chunks", flush=True)


if __name__ == "__main__":
    main()
