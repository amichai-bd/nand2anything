# Narration cue contract

All offsets are relative to the start of their scene, not the full film. Add canonical scene.startSeconds only when building the film timeline. Convert seconds to Remotion frames at the chosen FPS; quantization error is at most one frame.

Each cue contains canonical text, expanded spoken text (tts_text), start_sample/end_sample at24,000Hz, and start_seconds/end_seconds derived from those exact samples. These are independently synthesized sentence boundaries, not word-level forced alignment and not word-count estimates. The0.22s intersentence pause is outside both adjoining cues.

Normal scene cue IDs: scene-01-sentence-01, etc. Deliberately split natural clauses append -clause-01, -clause-02; parent_sentence_id preserves sentence identity. clause-map.json must reconstruct the original sentence exactly.
Scene7 cue IDs: scene-07-segment-01-sentence-01, etc. segment_index is zero based. Four montage segments have fixed offsets0,15,35,43s and lengths15,20,8,12s. Sentence cues sit within these slots. Scene7 audio is padded to exactly55seconds; per-segment speech may be shorter than the slot. Never truncate a sentence or stretch voice to match a slot. Revise speech or visuals if it overruns.

Generator source hash records exact canonical story bytes used; timing-only changes afterwards do not imply speech text changed, but should be reconciled explicitly. Audio SHA256 is final normalizedPCM. Normalization verifies sample count/rate unchanged. Keep full cue evidence file separate from any abbreviated UI timeline.

Animation should key to the semantic content of cues. If one sentence enumerates many features, show/highlight the group across that sentence. Do not invent exact per-word highlight timing; those words have no independently aligned timestamps.
