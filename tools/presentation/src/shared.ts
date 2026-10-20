import { staticFile } from "remotion";
import story from "../data/story.json";
import narratorEvidence from "../data/narration-cues.json";
export { story };
export type Scene = (typeof story.scenes)[number];
export type Clip = {
  src: string;
  offsetSeconds: number;
  durationSeconds: number;
  trimBeforeSeconds: number;
  label: string;
};
export type Narration = {
  src: string;
  durationSeconds: number;
  sha256?: string;
};
export type MediaProps = {
  motion: boolean;
  narration: Record<string, Narration>;
  clips: Record<string, Clip[]>;
  narrationCues?: Record<string, NarrationCue[]>;
  storyRevision?: Array<{
    number: number;
    startSeconds: number;
    durationSeconds: number;
    narration: string;
  }>;
  narrationManifestSha256?: string;
};
export const defaults: MediaProps = { motion: true, narration: {}, clips: {} };
export const fps = 30;
export const totalSeconds = story.scenes.reduce(
  (sum, s) => sum + s.durationSeconds,
  0,
);

export function localAsset(src: string): string {
  if (
    !src ||
    src.startsWith("/") ||
    src.includes("..") ||
    src.includes(":") ||
    src.includes("\\")
  ) {
    throw new Error(
      "Media must be a relative file beneath tools/presentation/public",
    );
  }
  return staticFile(src);
}

export function validateProps(props: MediaProps) {
  if (Object.keys(props.narration).length) {
    const expectedStory = story.scenes.map(
      ({ number, startSeconds, durationSeconds, narration }) => ({
        number,
        startSeconds,
        durationSeconds,
        narration,
      }),
    );
    if (JSON.stringify(props.storyRevision) !== JSON.stringify(expectedStory))
      throw new Error(
        "Stale story props: adopt narration, then run prepare_media.py.",
      );
    for (const [id, item] of Object.entries(props.narration)) {
      const evidence = narratorEvidence.scenes.find(
        (scene) => String(scene.number) === id,
      );
      const expectedCues = evidence?.cues.map((cue) => ({
        id: cue.id,
        startSeconds: cue.start_seconds,
        endSeconds: cue.end_seconds,
        text: cue.text,
      }));
      if (
        !evidence ||
        item.sha256 !== evidence.sha256 ||
        item.durationSeconds !== evidence.duration_seconds ||
        JSON.stringify(props.narrationCues?.[id]) !==
          JSON.stringify(expectedCues)
      )
        throw new Error(
          "Stale narrator identity or cues: regenerate/adopt and prepare props. Run the Python media preflight to verify actual file hashes.",
        );
    }
  }
  for (const [id, cues] of Object.entries(props.narrationCues ?? {})) {
    const scene = story.scenes.find((s) => String(s.number) === id);
    let end = 0;
    const ids = new Set<string>();
    for (const cue of cues) {
      if (
        !scene ||
        ![cue.startSeconds, cue.endSeconds].every(Number.isFinite) ||
        cue.startSeconds < end ||
        cue.endSeconds <= cue.startSeconds ||
        cue.endSeconds > scene.durationSeconds ||
        ids.has(cue.id) ||
        !cue.text
      )
        throw new Error("Invalid narration cue bounds or identity.");
      end = cue.endSeconds;
      ids.add(cue.id);
    }
  }
  for (const [id, item] of Object.entries(props.narration)) {
    const scene = story.scenes.find((s) => String(s.number) === id);
    if (
      !scene ||
      !Number.isFinite(item.durationSeconds) ||
      item.durationSeconds <= 0 ||
      item.durationSeconds > scene.durationSeconds
    ) {
      throw new Error(
        `Narration ${id} is invalid or longer than its scene; adjust timing, never silently truncate.`,
      );
    }
    localAsset(item.src);
  }
  for (const [id, clips] of Object.entries(props.clips)) {
    const scene = story.scenes.find((s) => String(s.number) === id);
    if (!scene || scene.number !== 7)
      throw new Error("Footage is supported in demo scene 7 only.");
    let end = 0;
    for (const clip of [...clips].sort(
      (a, b) => a.offsetSeconds - b.offsetSeconds,
    )) {
      if (
        ![
          clip.offsetSeconds,
          clip.durationSeconds,
          clip.trimBeforeSeconds,
        ].every(Number.isFinite) ||
        clip.offsetSeconds < end ||
        clip.durationSeconds <= 0 ||
        clip.trimBeforeSeconds < 0 ||
        clip.offsetSeconds + clip.durationSeconds > scene.durationSeconds
      )
        throw new Error("Clips overlap or exceed the demo scene.");
      localAsset(clip.src);
      end = clip.offsetSeconds + clip.durationSeconds;
    }
  }
}

export type SceneProps = {
  scene: Scene;
  motion: boolean;
  clips: Clip[];
  demoClips?: Clip[];
  cues?: NarrationCue[];
};

export type NarrationCue = {
  id: string;
  startSeconds: number;
  endSeconds: number;
  text: string;
};
/** Current spoken sentence; undefined during real silence. */
export const cueAt = (
  cues: NarrationCue[] | undefined,
  seconds: number,
): NarrationCue | undefined =>
  cues?.find((c) => seconds >= c.startSeconds && seconds < c.endSeconds);
/** First exact synthesized sentence containing any keyword, or an explicit preview fallback. */
export const cueStart = (
  cues: NarrationCue[] | undefined,
  keywords: string[],
  fallback = 0,
): number =>
  cues?.find((c) =>
    keywords.some((k) => c.text.toLowerCase().includes(k.toLowerCase())),
  )?.startSeconds ?? fallback;
