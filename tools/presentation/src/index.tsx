import React from "react";
import {
  AbsoluteFill,
  Composition,
  Html5Audio,
  Sequence,
  registerRoot,
} from "remotion";
import {
  defaults,
  fps,
  localAsset,
  story,
  totalSeconds,
  validateProps,
  type MediaProps,
} from "./shared";
import { TechnicalScene } from "./TechnicalScene";
import { ChipFactoryScene } from "./styles/ChipFactoryScene";
import { CinematicScene } from "./styles/CinematicScene";

import {ShortPresentation} from "./short/ShortPresentation";
import shortStory from "../data/short-story.json";

import {MediumPresentation} from "./medium/MediumPresentation";
import mediumStory from "../data/medium-story.json";

type Style = "technical" | "chip-factory" | "cinematic";
type Props = MediaProps & { visualStyle: Style };
const views = {
  technical: TechnicalScene,
  "chip-factory": ChipFactoryScene,
  cinematic: CinematicScene,
};
export const Presentation: React.FC<Props> = (props) => {
  validateProps(props);
  const View = views[props.visualStyle];
  let cursor = 0;
  return (
    <AbsoluteFill>
      {story.scenes.map((scene) => {
        const from = cursor;
        const duration = Math.round(scene.durationSeconds * fps);
        cursor += duration;
        const narration = props.narration[String(scene.number)];
        return (
          <Sequence
            key={scene.number}
            from={from}
            durationInFrames={duration}
            name={scene.title}
          >
            <View
              scene={scene}
              motion={props.motion}
              clips={props.clips[String(scene.number)] ?? []}
              demoClips={props.clips["7"] ?? []}
              cues={props.narrationCues?.[String(scene.number)] ?? []}
            />
            {narration && <Html5Audio src={localAsset(narration.src)} />}
          </Sequence>
        );
      })}
    </AbsoluteFill>
  );
};
const Root = () => (
  <>
    {([["MediumFactory","factory"],["MediumCinematic","cinematic"]] as const).map(([id,visualStyle])=><Composition key={id} id={id} component={MediumPresentation} durationInFrames={Math.round(mediumStory.durationSeconds*30)} fps={30} width={1920} height={1080} defaultProps={{visualStyle,narrationEnabled:false,mediaEnabled:false,motion:true}}/>)}
    {([ ["ShortFactory","factory"], ["ShortCinematic","cinematic"] ] as const).map(([id,visualStyle])=><Composition key={id} id={id} component={ShortPresentation} durationInFrames={shortStory.durationSeconds*30} fps={30} width={1920} height={1080} defaultProps={{visualStyle,narrationEnabled:false,mediaEnabled:false,motion:true}}/>)}
    {(
      [
        ["Technical", "technical"],
        ["ChipFactory", "chip-factory"],
        ["Cinematic", "cinematic"],
      ] as const
    ).map(([id, visualStyle]) => (
      <Composition
        key={id}
        id={id}
        component={Presentation}
        durationInFrames={Math.round(totalSeconds * fps)}
        fps={fps}
        width={1920}
        height={1080}
        defaultProps={{ ...defaults, visualStyle }}
      />
    ))}
  </>
);
registerRoot(Root);
