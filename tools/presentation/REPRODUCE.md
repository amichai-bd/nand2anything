# Reproduce and edit the three narrated videos

These commands run from `tools/presentation` in a checkout of this PR's branch
(`643-presentation-video-source`). They do not require the author's workstation,
credentials in files, a paid API, or private media in Git. The source repository
requires access. The public showcase is https://amichai-bd.github.io/nand2anything/ .

## 1. Clean source preview

Prerequisites: Node 22+ and npm; Python 3.10+ for content tools; Python 3.12 was
tested for the pinned voice dependencies. FFmpeg and ffprobe must be on PATH.
The examples use a POSIX shell. On Windows, use WSL or adapt venv paths to
`Scripts/python.exe`. Follow the tools' official installation instructions.

```sh
cd tools/presentation
npm ci
npm run validate
npm test
npm run typecheck
npm run studio
```

This previews the animated layout with placeholders and no voice. Browser
setup may download Remotion's supported browser on first use. Read
https://www.remotion.dev/docs/license for your organization/use before production.
The reviewed source does not configure paid services or publication.

## 2. Local voice environment and pinned models

```sh
python3 -m venv ../../workdir/presentation/voice-venv
VOICE_PY=../../workdir/presentation/voice-venv/bin/python
"$VOICE_PY" -m pip install -r requirements-voice.txt
MODELS=../../workdir/presentation/kokoro-models
mkdir -p "$MODELS"
curl --fail --location --output "$MODELS/kokoro-v1.0.onnx" \
  https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx
curl --fail --location --output "$MODELS/voices-v1.0.bin" \
  https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin
"$VOICE_PY" -c 'from pathlib import Path; from inference_contract import verify_models; verify_models(Path("../../workdir/presentation/kokoro-models")); print("Pinned model hashes verified")'
```

Only use the verified upstream files. The generator enforces their SHA-256s
before loading the model; it does not silently accept another model with the
same filename. Kokoro-82M is Apache-2.0; kokoro-onnx is MIT. Keep applicable
upstream notices when distributing dependencies. See README for exact hashes
and source/license links. Models remain in ignored `workdir/`.

The CLI sets `ORT_DISABLE_TELEMETRY=1` before ONNX initialization. Launch it in
a fresh process, not a notebook that already imported the runtime. No script
or audio is sent to a speech service. This is a synthetic English narrator,
not a voice clone. Original Hebrew footage audio is muted by every style.

## 3. Copy the authorized source footage

Download the three original MP4s from the owner's shared OneDrive folder using
an authorized account, to a local directory of your choice. No authenticated
share URL or token is stored here. Preserve the originals, then copy them:

```sh
FOOTAGE_DIR="$HOME/Downloads/nand2anything-footage"  # replace with your local folder
mkdir -p public/footage
cp "$FOOTAGE_DIR/VID-20261018-WA0031.mp4" public/footage/
cp "$FOOTAGE_DIR/VID-20261018-WA0032.mp4" public/footage/
cp "$FOOTAGE_DIR/VID-20261018-WA0033.mp4" public/footage/
cp footage.example.json props.local.json
```

The asset-free recipe maps original source ranges to the 55-second montage:

| Original file | Source range | Montage start | Content |
| --- | --- | --- | --- |
| WA0031 | 30–45 s | 0 s | Mario / Game Boy-compatible system |
| WA0032 | 29–49 s | 15 s | Freedoom |
| WA0033 | 10–18 s | 35 s | Linux boot / shell |
| WA0033 | 87–99 s | 43 s | Linux ASCII donut |

These are editorial excerpts, not controlled performance measurements.
Keep `public/`, local props, model files and films out of Git. Private editing
permission does not establish public game-footage redistribution rights.
If footage is unavailable, use `cp props.example.json props.local.json` instead.
The default examples keep motion enabled.

## 4. Generate, adopt, validate, then render

```sh
"$VOICE_PY" generate_narration.py --models "$MODELS" \
  --clause-map data/clause-map.json --normalize \
  --manifest narration-cues.local.json
python3 edit_content.py adopt-narration --manifest narration-cues.local.json
python3 prepare_media.py --base props.local.json
python3 presentation.py validate --props props.local.json
python3 prepare_footage.py --props props.local.json
"$VOICE_PY" render_drafts.py --props props.optimized.local.json --qa
```

If you have no footage, omit `prepare_footage.py` and render `props.local.json`.
Do not run QA with a Python interpreter that lacks NumPy: the renderer uses
its own interpreter for QA, hence `"$VOICE_PY"` above. All three exports are
1080p H.264/AAC, under ten minutes, under ignored `workdir/presentation/`.
The sequential renderer avoids browser/decoder contention and writes source,
props, private-media and output hashes. Do not edit inputs while it runs.

Narration must fit its scene and every montage speech slot. An overrun is an
error, never silently trimmed. If a new voice/speed exceeds a scene, revise
that scene's `durationSeconds` or its text, run the editing steps below, and
regenerate. Increasing a non-montage scene shifts later starts; montage slots
and clip offsets must still agree. The total may not exceed 600 seconds.

## 5. Make changes without stale voice, timing or captions

Keep scene numbers/order stable unless you also adapt the style components.
Feature inventories are visible detail; `narration` is the selective spoken
script. For montage scene 7, edit `narrationSegments` and the combined
`narration` consistently. Clause-map entries must reconstruct their sentence.

After any story edit:

```sh
python3 edit_content.py sync-story
```

This recomputes starts, timing labels, spoken word counts and the total. It does
not synthesize speech, infer per-word timings, or modify the original footage.

For changed speech, regenerate all scenes using step 4, or regenerate selected
scenes into a separate partial manifest and merge explicitly:

```sh
"$VOICE_PY" generate_narration.py --models "$MODELS" \
  --clause-map data/clause-map.json --normalize --scenes 6 \
  --manifest narration-partial.local.json
python3 edit_content.py adopt-narration \
  --manifest narration-partial.local.json --merge-existing
```

The merge preserves unchanged verified entries and rejects changed model/voice
settings. It still requires all current narration text to match, every WAV hash
to match, and all speech to fit. Never overwrite the complete canonical manifest
with a partial file. Check semantic cue IDs in `data/visual-beats.json` and the
style handlers when adding/removing/reordering sentences.

For visual or compatible timing-only edits with exactly unchanged speech:

```sh
python3 edit_content.py adopt-narration --reconcile-unchanged-text
```

That explicit reconciliation validates canonical text and all timing bounds;
it cannot approve changed narration or stretch audio. Adoption updates the
canonical measured cue file and SRT together. Rebuild props after adoption:

```sh
python3 prepare_media.py --base props.local.json
python3 presentation.py validate --props props.local.json
python3 prepare_footage.py --props props.local.json  # if using footage
"$VOICE_PY" render_drafts.py --props props.optimized.local.json --qa
```

Prepared props bind the current story and narration evidence. Stale props or
changed audio are rejected, including same-duration substitutions. Silent
placeholder previews remain available without private files. Run `npm test`
and `npm run typecheck` after source/content changes, then review actual output.

## 6. Optional selectable captions, not burned-in text

`data/narration.srt` uses actual sentence/clause boundaries and canonical English,
not guessed word alignment. Load it as a sidecar in a compatible player, or add
a selectable English subtitle track without re-encoding video/audio:

```sh
python3 mux_captions.py --video ../../workdir/presentation/Technical.mp4 \
  --receipt ../../workdir/presentation/render-manifest.local.json \
  --output ../../workdir/presentation/delivery/Technical-captioned.mp4
```

Repeat for the other styles if desired. The helper requires a new output path,
requires the matching movie hash and exact current story/cue hashes from its
render receipt, checks current captions/duration, verifies encoded video/audio hashes remain
unchanged, and writes a remux receipt. The receipt records the actual subtitle disposition. Some MP4 muxers/players
select the first subtitle by default despite the requested disabled disposition.
Keep the original uncaptioned MP4 for guaranteed no embedded subtitles.
Player subtitle controls vary; if your
mobile player does not expose them, use the sidecar in a compatible player.
Do not label a signal/ASR check as subjective listening approval.
