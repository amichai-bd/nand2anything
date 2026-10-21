# Engineering-factory presentation source

Owner: repository-wide presentation tooling, issue #643. This is a reviewable
first narrated-video draft, not an approved final movie. No hardware or project software is
changed. The full factory story covers HW, RTL, DV, software, FPGA, build,
DevOps, Git/GitHub, CI, QA and regression across four working-system examples.

## Single source and layout

- `data/story.json`: scenes, durations, spoken English script, feature groups,
  visual direction and technical source links. Total target: 523 s (8:43).
- `data/performance.json`: explicitly historical evidence snapshot from the
  repository's performance owners. Matched benchmark identities, before/after
  commits, tradeoffs and limitations are included. Update it from those owners,
  not from a guessed trend. Snapshot source blob SHAs are recorded.
- `src/index.tsx`: three 1920×1080, 30 fps Remotion compositions.
  `Technical` uses architectural panels and evidence cards; `ChipFactory` uses
  conveyors, robotic workstations and production flow; `Cinematic` uses
  demo-led editorial motion and semantic typography. Style modules share the
  same story, narration, footage and sample-measured cue contract.
  Rich feature panels are paginated within Linux's existing scene duration.
  The performance scene presents six separate matched boot-IPC examples;
  a separate physical-FPS observation page is explicitly not a matched A/B gain.
  Broader benchmark/FPS/clock evidence remains in the ledger for later editing.
- `review/`: portable, responsive HTML storyboard generator and its styles.
  It reads the same story and performance data as the video source.
- `presentation.py`: content validation, optional real-media duration checks,
  and offline HTML review generation.
- `public/`: ignored local-only input media. No footage, voice recordings,
  commercial game data, fonts or generated renders are distributed in Git.

Project facts remain owned by linked architecture/HAS/spec documents, not this
presentation snapshot. Game Boy LR35902 is not NES. Mario has triple buffers;
Doom has double pixel/palette buffers. Linux's font-memory architecture is
custom but its glyphs are upstream Linux assets. No fabricated-silicon/tapeout,
AI productivity benchmark, or universal performance speedup is claimed.

For a clean checkout, follow the complete [reproduction and editing recipe](REPRODUCE.md).
It covers model checks, local footage, captions, partial voice regeneration and stale-props protection.

## Setup and preview

From the repository root:

```sh
cd tools/presentation
npm ci
npm run validate
npm test
npm run typecheck
npm run review
npm run studio
```

Requirements: Python 3.10+ for content tools, Python 3.12 (tested) for the pinned voice stack, Node 22+, npm, FFmpeg and ffprobe. Exact JS dependency versions are
locked; do not use a globally mismatched Remotion CLI. HTML generation and
Python unit tests need no Node/browser/network. Studio and rendering need a
supported Chrome/Chromium environment; Remotion may download its browser on
first use. Review Remotion's license for the intended organization/use before
production: https://www.remotion.dev/docs/license . No paid services are used
or configured here.

Open `workdir/presentation/storyboard.html` in a browser for offline editorial
review. The generated HTML has no external dependencies or media embeds.
Run Studio for the actual video layout/timeline. Motion defaults ON: scene
cuts and inventory pages are deterministic; optional entrance fades are enabled
with `motion: true` in props. All timing is frame-based, not wall-clock driven.

```sh
npm run bundle
npm run still -- --frame=6330
npm run smoke
# Render the current draft:
npm run render
```

Outputs belong under the repository's ignored `workdir/presentation/`, never
source directories. `smoke` renders only two seconds at half resolution, not
the full film. Bundle/typecheck success is not visual or render validation.
Use `--browser-executable=/absolute/path/to/chrome` only with an already
available supported browser and normal environment permissions.

## Add authorized local voice and footage

Copy only authorized local files into `public/`, then copy
`props.example.json` to ignored `props.local.json`. Empty maps intentionally
produce a silent placeholder draft. The optional local Kokoro generator creates neural English narration without
sending scripts to a service. It does not transcribe the Hebrew source audio.

Use the generation → adoption → prepared-props sequence in [REPRODUCE.md](REPRODUCE.md).
`prepare_media.py` writes scene-numbered narration entries, exact measured cue
maps, audio hashes and a current story/evidence binding. Do not hand-edit those
fields or reuse old props after changing the script. Rich feature inventories
are not intended to be read verbatim.

`data/narration-cues.json` retains exact sample offsets, hashes and expanded
spoken text; `data/narration.srt` is refreshed from the same boundaries.
Narration begins at scene start. Long narration is rejected rather than clipped.
See `CUE-CONTRACT.md`; no per-word timing is inferred from text length.

Demo scene 7 accepts ordered local footage segments. This example describes a
15 s excerpt starting 30 s into a local clip, beginning at demo-scene time 0:

```json
{"motion":false,"narration":{},"clips":{"7":[{"src":"footage/mario.mp4","offsetSeconds":0,"durationSeconds":15,"trimBeforeSeconds":30,"label":"Game Boy-compatible platform"}]}}
```

All source footage audio is explicitly muted. Scene narration replaces it;
with no narration the demo is silent. Keep Mario/game-footage publication
rights review separate from private editing; do not assume the right to
redistribute ROMs, games or a final public film. Clips must fit within the
55-second demo scene. Gaps retain the visible placeholder; overlapping clips,
external URLs, missing files and out-of-range trims fail validation.

```sh
python3 -B presentation.py validate --props props.local.json
npm run studio -- --props=props.local.json
npm run render -- --props=props.local.json
```

The media preflight uses ffprobe to compare declared and actual durations;
always run it before rendering media-enabled props. Paths must stay inside
`public/`, including symlink resolution. Never put credentials in props.

## Evidence and performance editorial rules

- Never add/multiply gains across different baselines, tiers or benchmarks.
- Frozen microbenchmark IPC, weighted boot IPC, simulated donut slice FPS,
  board full-frame FPS, operating clock and Fmax are different quantities.
- SDRAM running at 100 MHz does not mean the CPU runs at 100 MHz.
- Physical observations are not matched A/B deltas unless the source proves it.
- Keep unchanged results and tradeoffs; more complexity does not guarantee gain.
- Cite exact revision/configuration/image identities. Historical evidence is
  not qualification of current main. See ledger methodology/review limitations.
- Author runs validation; independent reviewer audits evidence without reruns.

## Delivery boundary

This increment provides source, editable content, HTML review and a first
narrated animated draft on the owner's request. Final story/voice approval,
Hebrew transcription (if later needed), publication-rights selection and
complete final visual/listening QA remain subsequent steps.
No publishing workflow, external TTS key, automated deployment or hardware
access is introduced.

## Reproduce local neural narration

`generate_narration.py` reads the editable script and writes scene WAV files
and an ignored manifest with durations, spoken text and source hash.
It uses Kokoro-82M v1.0 through kokoro-onnx 0.6.1. Default draft voice is
`af_heart` at speed 0.98. The optional dependency set is separately pinned in
`requirements-voice.txt`; it is not needed for HTML, source tests or rendering
when narration WAVs already exist. No API key or paid service is used.

```sh
python3 -m venv ../../workdir/presentation/voice-venv
../../workdir/presentation/voice-venv/bin/pip install -r requirements-voice.txt
../../workdir/presentation/voice-venv/bin/python generate_narration.py \
  --models /path/to/authorized-local-kokoro-models \
  --clause-map data/clause-map.json --normalize \
  --manifest narration-cues.local.json
python3 edit_content.py adopt-narration --manifest narration-cues.local.json
python3 prepare_media.py --base props.local.json
```

Models are not downloaded by this script or committed to Git. Expected files:
`kokoro-v1.0.onnx` (SHA256
`7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5`)
and `voices-v1.0.bin` (SHA256
`bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d`).
The model is Apache-2.0 and wrapper is MIT; retain upstream notices when
distributing model/runtime dependencies. Audio generated here is a synthetic
narrator, not a clone of the owner's voice. Inspect durations, adopt the measured
manifest and rebuild local props with prepare_media.py; do not copy durations
manually. Run the media preflight before rendering.

Verified upstream model downloads and notices:
- https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx
- https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin
- Wrapper/license: https://github.com/thewh1teagle/kokoro-onnx
- Original model/license: https://huggingface.co/hexgrad/Kokoro-82M

## Render all three styles

After media preflight, use the validated sequential wrapper for all styles:

```sh
python3 render_drafts.py --props props.local.json
```

The `npm run render`, `render:factory` and `render:cinematic` shortcuts also use
this wrapper, so media hashes/provenance are checked before a render. Direct
Remotion Studio validates script/cue identity but is not an actual-file hash
preflight; prepare and validate props before using Studio with private media.

The default output is 1080p H.264 with AAC narration. Original Hebrew audio is
muted everywhere, including repeated project excerpts. Project excerpts are
replayed for explanation; the dedicated montage uses fixed source segments.
No motion or narrator service is called at render time. Remotion may require
its supported browser download on first use.

`prepare_media.py` verifies exact WAV hashes and real durations before mapping
the manifest into local props. Re-generating speech may yield new durations:
use its own manifest and revalidate; never reuse stale cue offsets. If the
script changes, update committed cue evidence and captions together after
review. Missing private media does not break default silent placeholder previews.
The HTML remains an editorial companion, not the requested video deliverable.

For the same bounded-memory sequential rendering plus source/output receipts:

```sh
../../workdir/presentation/voice-venv/bin/python render_drafts.py --props props.local.json --qa
```

Optional `--styles Technical` renders just one composition. `--qa` requires
numpy from the voice dependency set. It checks actual decoded H.264/AAC duration
and per-scene narrator correlation, then extracts before/after/middle frames.
This detects gross missing, shifted or altered speech; short low-energy omissions
can still pass correlation thresholds. It is not a substitute for
listening or reviewing the resulting images. No upload or publication occurs.

For efficient repeated footage decoding, optionally prepare private excerpts:

```sh
python3 prepare_footage.py --props props.local.json
../../workdir/presentation/voice-venv/bin/python render_drafts.py --props props.optimized.local.json --qa
```

This creates muted 30 fps, CRF-18 local excerpts, preserves the original source
files, and records source/derived hashes and exact trim ranges. Derived files
remain ignored under public/excerpts. Render receipts bind the source, props,
audio and video hashes; source/media changes during a render reject its receipt.

## Historical source-size progression

`data/project-size.json` reads the code snapshot embedded in the four showcase
SVGs at source revision 70580f3. Their code counts are stamped 6749097, whose
full commit is dated 2026-10-11. RTL counts are 1,043 / 6,243 / 9,295 / 22,749
nonblank tracked project lines. Third-party paths are excluded and shared
common code is reported separately. These source-size bars are not chip area,
quality, development effort or a direct complexity metric. Exact source/spec
permalinks and blob identities are retained in the data file.

Avoid concurrent full renders and independent browser-still batches on a small
executor. The sequential helper uses a 120-second frame timeout and bounded
video decode cache. Timing/quality checks remain strict; a timeout is a render
failure, not a completed artifact. AAC decode QA permits at most two 24 kHz
samples of boundary quantization (83 microseconds), records the chosen shift,
and never treats a frame- or word-scale shift as normal.

### Local inference privacy

The narrator helper sets `ORT_DISABLE_TELEMETRY=1` before importing ONNX
Runtime. This is the documented full process-lifetime 1DS opt-out; calling
`disable_telemetry_events()` only after import can be too late for an
initialization event. See [ONNX Runtime privacy controls](https://github.com/microsoft/onnxruntime/blob/main/docs/Privacy.md).
Use the CLI in a fresh process, not an interpreter that already initialized
the runtime. Model downloads are explicit; audio and script are not submitted
to an inference service.

## Short male-narrated editions

For the independent 2–3 minute ChipFactory and Cinematic versions, see
[SHORT-VIDEOS.md](SHORT-VIDEOS.md). These preserve the original long films and
use separate scripts, measured male-voice cues, timings and local outputs.

## Expanded 3–4 minute films

`MediumFactory` and `MediumCinematic` are separate from all five earlier versions.
See [MEDIUM-VIDEOS.md](MEDIUM-VIDEOS.md) for measured male narration, tightly joined
sections, and rerendering; [MEDIUM-SOURCES.md](MEDIUM-SOURCES.md) lists the original
architecture references, labeled Tetris assets, and historical comparison boundaries.
