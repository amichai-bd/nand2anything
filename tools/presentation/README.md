# Engineering-factory presentation source

Owner: repository-wide presentation tooling, issue #643. This is a reviewable
first draft, not an approved final movie. No hardware or project software is
changed. The full factory story covers HW, RTL, DV, software, FPGA, build,
DevOps, Git/GitHub, CI, QA and regression across four working-system examples.

## Single source and layout

- `data/story.json`: scenes, durations, spoken English script, feature groups,
  visual direction and technical source links. Total target: 535 s (8:55).
- `data/performance.json`: explicitly historical evidence snapshot from the
  repository's performance owners. Matched benchmark identities, before/after
  commits, tradeoffs and limitations are included. Update it from those owners,
  not from a guessed trend. Snapshot source blob SHAs are recorded.
- `src/index.tsx`, `src/style.css`: 1920×1080, 30 fps Remotion composition.
  Rich feature panels are paginated within Linux's existing scene duration.
  The performance scene presents six separate matched boot-IPC examples;
  broader benchmark/FPS/clock evidence remains in the ledger for later editing.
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

Requirements: Python 3.10+, Node 22+ and npm. Exact JS dependency versions are
locked; do not use a globally mismatched Remotion CLI. HTML generation and
Python unit tests need no Node/browser/network. Studio and rendering need a
supported Chrome/Chromium environment; Remotion may download its browser on
first use. Review Remotion's license for the intended organization/use before
production: https://www.remotion.dev/docs/license . No paid services are used
or configured here.

Open `workdir/presentation/storyboard.html` in a browser for offline editorial
review. The generated HTML has no external dependencies or media embeds.
Run Studio for the actual video layout/timeline. Motion defaults OFF: scene
cuts and inventory pages are deterministic; optional entrance fades are enabled
with `motion: true` in props. All timing is frame-based, not wall-clock driven.

```sh
npm run bundle
npm run still -- --frame=6600
npm run smoke
# Only after story/voice approval:
npm run render
```

Outputs belong under the repository's ignored `workdir/presentation/`, never
source directories. `smoke` renders only two seconds at half resolution, not
the full film. Bundle/typecheck success is not visual or render validation.
Use `--browser-executable=/absolute/path/to/chrome` only with an already
available supported browser and normal environment permissions.

## Add approved local voice and footage later

Copy only authorized local files into `public/`, then copy
`props.example.json` to ignored `props.local.json`. Empty maps intentionally
produce a silent placeholder draft. This package does not generate TTS, send
scripts to a service, or transcribe Hebrew audio.

A narration entry is keyed by scene number; `src` is relative to `public/`:

```json
{"motion":false,"narration":{"1":{"src":"voice/scene-01.wav","durationSeconds":42.6}},"clips":{}}
```

Measure the actual duration with ffprobe, update the JSON value, and adjust
scene durations/start times if needed. Long narration is rejected rather than
silently clipped. Narration begins at its scene start. This is a scene-level
voiceover plan, not word-timed subtitles. Rich feature inventories are not
intended to be read verbatim.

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

This increment provides source, editable content and a first HTML draft, not a
finished narrated video. Story approval, voice audition, Hebrew transcription,
final media/rights selection and final render/visual QA are subsequent steps.
No publishing workflow, external TTS key, automated deployment or hardware
access is introduced.
