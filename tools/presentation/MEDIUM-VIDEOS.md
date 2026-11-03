# Three-to-four-minute male-narrated versions

`MediumFactory` and `MediumCinematic` are independent full-HD, 30 fps films.
They use `data/medium-story.json`, `data/medium-narration.json`, the optional
`data/medium-narration.srt` sidecar, and `public/voice-medium/` WAVs. Their default
output is `workdir/presentation/medium-final/`. The existing long and short
stories, narration, compositions, and exported films are not overwritten.

The nine scenes cover the opening, engineering factory, Hack/nand2tetris,
Game Boy-compatible nand2mario, Freedoom/nand2doom, Linux, measured complexity,
the issue/branch/review workflow, and the closing. Project-authored code being
100% AI-generated is an owner-reported claim, not an independent audit; it does
not attribute upstream software, architectures, or third-party assets to AI.
The source-size and FPGA-resource comparison has distinct provenance in
`data/complexity-evidence.json` and `data/architecture-resources.json`. Values
are not interchangeable measures of a single universal complexity score.

## Voice and section timing

The selected synthetic male English voice is Kokoro `am_michael`, with a
base speed of 1.35, slightly slower than the short film's 1.5. Per-scene
calibration is recorded in `voice.sceneSpeeds` in the story and in each
manifest scene's `voice`, `speed`, and `source_sha256_at_synthesis`. Use the
medium generation wrapper so those overrides are actually synthesized, not
just written into metadata. The target is approximately 170 written words per
minute; speed parameters are not guaranteed word rates. QA reports the measured
rate including pauses, and preserves each scene's actual synthesis speed.

Each sentence is synthesized independently with exact 24,000 Hz sample cues.
The current story specifies a 0.10-second intersentence pause. Each generated
scene already contains a 0.25-second lead and a 0.35-second tail. Preparation
therefore rounds only the measured audio length up to one 30 fps frame; it
never adds the shared generator's legacy 1.5-second breathing-room suggestion.
Only the final scene receives an additional 0.5-second ending hold.

The section pause is measured from the previous scene's last cue end to the
next scene's first cue start. With these generated lead/tail values, that gap
is approximately 0.600–0.633 seconds. Validation rejects gaps below 0.30 or
above 0.75 seconds; QA lists every exact gap and whether it is within the
preferred 0.30–0.70-second range. These are measured sentence boundaries, not
phoneme-level estimates of audible silence. Fractional scene starts and
lengths are derived from integer frames, without accumulating rounded seconds.

## Preview and preparation

See `REPRODUCE.md` for Node/Python prerequisites, pinned voice dependencies,
official model hashes, licensing, local inference privacy settings, and the
original authorized footage copy recipe. From `tools/presentation`:

```sh
npm ci
npm run studio
```

Select either medium composition. Local-media and narration flags must be
enabled to review the supplied media; placeholder previews do not establish
that source files exist. The Hack scene uses `public/tetris/project-demo.mp4`,
a locally assembled clip from verified repository images/animation, not
relabelled Game Boy, Doom, or Linux footage. Its source provenance is retained
with the medium evidence. Reproduce that clip from the recorded source assets
before running media validation, just as for the original private footage.

```sh
VOICE_PY=../../workdir/presentation/voice-venv/bin/python
MODELS=../../workdir/presentation/kokoro-models
"$VOICE_PY" generate_medium_narration.py --models "$MODELS"
python3 medium_video.py prepare --manifest medium-narration.local.json
python3 medium_video.py validate --media
npm test
npm run typecheck
```

The wrapper invokes the unchanged shared generator separately for each speed
group, normalizes audio, and merges complete measured scenes with actual
per-scene voice/speed provenance. Preparation reconciles only the independent
medium timeline. It validates the complete candidate, including exact text,
beat-to-sentence mapping, measured samples, audio hashes, video durations,
voice/speed provenance, source binding, and transition gaps before replacing
the canonical story, cue JSON, and SRT. It refuses a total outside 180–240
seconds. Revise the script or calibrated synthesis settings rather than
truncating speech. Updating prose requires regenerating its sentence cues.

## Render and verify

```sh
"$VOICE_PY" medium_video.py render
"$VOICE_PY" qa_medium.py ../../workdir/presentation/medium-final/MediumFactory.mp4 \
  --output ../../workdir/presentation/medium-final/MediumFactory-qa
"$VOICE_PY" qa_medium.py ../../workdir/presentation/medium-final/MediumCinematic.mp4 \
  --output ../../workdir/presentation/medium-final/MediumCinematic-qa
```

Both styles export sequentially with bounded video caches, two render workers,
one off-thread video thread, H.264/AAC, and full composition scale.

The final narration is assembled separately on an exact sample timeline:
each 30 fps frame is exactly 800 samples at 24,000 Hz. Verified PCM16 scene
WAVs are inserted without stretching, overlap, truncation, or millisecond
rounding. This avoids Remotion/FFmpeg delay filters rounding fractional
scene starts to whole milliseconds. The renderer retains a `.remotion.mp4`
intermediate, then replaces only its audio in the delivered `MediumFactory.mp4`
or `MediumCinematic.mp4` with one 48 kHz AAC narration track. The encoded video
packets are copied, never re-encoded, and their SHA-256 must remain identical.

The receipt records source, props, local media, assembled narration, original render and
final-video SHA-256s, the unchanged encoded-video hash, effective timing, and
commands. Intermediate files remain local for inspection. A source, props,
or media change during rendering invalidates the export. Keep inputs unchanged until both styles finish.

QA verifies 1920×1080, 30 fps, expected frame count where reported, codecs and
film duration. It decodes the delivered MP4 and correlates every scene and
sentence against the measured WAV; the only alignment tolerance is two audio
samples, never a frame or a word. Every section's cue-to-cue gap is recorded,
along with the decoded gap signal level. It extracts start, middle and final
frames from each scene for review. Inspect those encoded frames and listen to
the actual exports before delivery: signal QA is not subjective listening or
visual approval. Original footage audio remains muted; captions are optional
sidecars, not burned into the image.

To repair an already rendered medium MP4 without repeating video rendering:

```sh
"$VOICE_PY" sample_exact_audio.py ../../workdir/presentation/medium-final/MediumFactory.mp4 \
  --render-receipt ../../workdir/presentation/medium-final/render-manifest.local.json \
  --output ../../workdir/presentation/medium-repair/MediumFactory.mp4 \
  --qa-output ../../workdir/presentation/medium-repair/Factory-qa
```

Use a different output path; the original stays intact. Repair audio, MP4,
and QA outputs must be outside the presentation source package to protect
source assets. Existing derived outputs are rejected unless `--replace` is
explicitly supplied; source/input aliases remain forbidden even then. The
required original-render receipt binds the movie filename and SHA-256 to the
current visual sources, story, props, and complete media set before any writes.
Maintenance Python edits are allowed without weakening those bindings. The normal
`medium_video.py render` command already performs this step automatically.
Strict encoded-audio QA still allows only ±2 samples; its tolerance was not
relaxed to hide the original millisecond-rounding issue.

This workflow is local and private. It neither publishes films nor changes
repository merge state, and permission to edit private drafts does not imply
public redistribution rights for all underlying assets.

## Architecture / transposed comparison revision

The comparison now has one project per row and one metric per column, retaining
all original values, metric-specific bar scales and historical-build caveats.
The four project introductions replace generic prose with verified architectural
mechanisms and compact RTL flow diagrams beside matching project media.
Regenerated male narration is 587 canonical words / 41 cues / 217.167 seconds,
about 162.68 written words per minute including track pauses. Acronyms are expanded
for speech. The voice and speed settings are unchanged; section gaps remain
0.607–0.632 seconds. No measured performance or silicon-area claims were added.
