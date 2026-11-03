# Two-minute male-narrated versions

The short versions are independent of the existing 8:43 films:
`ShortFactory` and `ShortCinematic` use `data/short-story.json`, separate measured
`data/short-narration.json` cues, and `public/voice-short/` WAVs. Long-story data,
long voice files and the three original compositions remain unchanged.

The script is approximately 420 words. The selected synthetic male English
voice is Kokoro `am_michael`, speed 1.5, with 0.14-second sentence pauses.
A speed parameter is not a guaranteed words-per-minute value; scene lengths
are derived from the actual generated audio, with brief breathing room.
No female track is pitch-shifted or accelerated. See README and REPRODUCE for
pinned dependencies, official model hashes, local inference privacy settings,
licenses and the authorized original-footage copy recipe.

## Preview

```sh
npm ci
npm run studio
```

Choose either short composition. Defaults are silent placeholders until local
media is enabled. Both styles display recorded FPGA footage in every scene.
The Hack section explicitly labels the reused platform footage as not Tetris
gameplay; no missing Hack recording is invented.

## Generate and render

Run from `tools/presentation`, using the voice environment and model directory
created by REPRODUCE.md:

```sh
VOICE_PY=../../workdir/presentation/voice-venv/bin/python
MODELS=../../workdir/presentation/kokoro-models
"$VOICE_PY" generate_narration.py --story data/short-story.json \
  --models "$MODELS" --voice am_michael --speed 1.5 --pause 0.14 \
  --output public/voice-short --manifest short-narration.local.json --normalize
python3 short_video.py prepare --manifest short-narration.local.json
python3 short_video.py validate --media
npm test
npm run typecheck
"$VOICE_PY" short_video.py render
"$VOICE_PY" qa_short.py ../../workdir/presentation/short-final/ShortFactory.mp4 \
  --output ../../workdir/presentation/short-final/ShortFactory-qa
"$VOICE_PY" qa_short.py ../../workdir/presentation/short-final/ShortCinematic.mp4 \
  --output ../../workdir/presentation/short-final/ShortCinematic-qa
```

Preparation validates a complete candidate before replacing canonical inputs,
resizes scenes from measured speech and refuses a total outside 120–180 seconds.
If the revised script exceeds that bound, shorten or rephrase it; do not trim
speech. Each `beats` entry corresponds to one measured sentence, in order.
Adding/removing sentences requires updating those beat labels. Canonical text,
cue samples, male voice identity, speed, media hashes and clip bounds are checked.

The renderer exports styles sequentially with source, props, media and film
hashes. Keep inputs stable while rendering. Inspect the extracted encoded
frames and listen to the result; signal QA is not subjective listening approval.
`data/short-narration.srt` is an optional sidecar, not burned into the films.
Original Hebrew audio is muted. Public footage distribution rights remain
separate from permission to edit these private drafts. No upload or publication
is performed by this workflow.
