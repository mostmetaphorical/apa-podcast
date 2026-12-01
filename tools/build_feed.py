#!/usr/bin/env python3
"""Write feed.json from scripts/*.txt headers and the rendered files in episodes/.

The Recovery Study app reads feed.json (raw.githubusercontent.com) to find new
episodes and new versions of old ones. An episode appears in the feed only once
its MP3 exists. Older MP3 versions are deleted so the repo stays small.
"""
import glob
import json
import os
import re


def header(path):
    meta = {}
    for line in open(path, encoding="utf-8"):
        if line.startswith("#!"):
            k, _, v = line[2:].partition(":")
            meta[k.strip()] = v.strip()
    return meta


def main():
    eps = []
    keep = set()
    for script in sorted(glob.glob("scripts/*.txt")):
        m = header(script)
        if "id" not in m:
            continue
        stem = f"{m['id']}-v{m.get('version', '1')}"
        mp3 = f"episodes/{stem}.mp3"
        if not os.path.exists(mp3):
            print("not rendered yet:", stem)
            continue
        keep.add(stem)
        ch = json.load(open(f"episodes/{stem}.chapters.json"))
        eps.append({
            "id": m["id"], "version": int(m.get("version", 1)),
            "number": int(m.get("number", re.sub(r"\D", "", m["id"]) or 0)),
            "title": m.get("title", m["id"]), "description": m.get("description", ""),
            "published": m.get("published", ""), "changes": m.get("changes", ""),
            "file": mp3, "bytes": os.path.getsize(mp3), "duration": ch["duration"],
            "chapters": ch["chapters"], "transcript": f"episodes/{stem}.transcript.txt",
        })
    for f in glob.glob("episodes/*"):
        stem = re.sub(r"\.(mp3|chapters\.json|transcript\.txt|segments\.tsv)$", "", os.path.basename(f))
        if stem not in keep and stem.rsplit("-v", 1)[0] in {e["id"] for e in eps}:
            os.remove(f)
            print("removed old version:", f)
    eps.sort(key=lambda e: e["number"])
    json.dump({"show": "The Recovery Room", "episodes": eps}, open("feed.json", "w"), indent=1, ensure_ascii=False)
    print(len(eps), "episodes in feed.json")


if __name__ == "__main__":
    main()
