# The Recovery Room

Study podcast for APA! clinic surgery recovery, played by the Recovery Study app.

- `scripts/` — one script per episode. The `#!` header gives its id, number, version and title.
- `episodes/` — rendered MP3s, chapters and transcripts (made by GitHub Actions; don't edit by hand).
- `feed.json` — what the app reads to find new episodes and new versions.

**Add an episode:** push a new script to `scripts/`. **Re-record one:** edit its script and raise `#! version:`.
The *Render episodes* workflow renders anything missing (about 1 minute of compute per minute of audio)
and rebuilds `feed.json`. The app shows the new episode the next time it checks the feed.

Voices: Kokoro (Apache-2.0), voices `af_heart` (narrator) and `bf_emma` (co-host).
This is a study aid, not an official APA! protocol.
