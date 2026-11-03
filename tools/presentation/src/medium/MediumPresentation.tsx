import React from 'react';
import {AbsoluteFill,Html5Audio,Sequence} from 'remotion';
import {content,MediaEnabled} from './shared';
import narration from '../../data/medium-narration.json';
import {localAsset,type NarrationCue} from '../shared';
import {MediumFactory} from './MediumFactory';
import {MediumCinematic} from './MediumCinematic';
export type MediumProps={visualStyle:'factory'|'cinematic';narrationEnabled:boolean;mediaEnabled:boolean;motion:boolean};
const recorded=narration as unknown as {voice:string;scenes:Array<{number:number;path:string;duration_seconds:number;cues:Array<{id:string;start_seconds:number;end_seconds:number;text:string}>}>};
export const MediumPresentation:React.FC<MediumProps>=(props)=>{
 const View=props.visualStyle==='factory'?MediumFactory:MediumCinematic;
 return <AbsoluteFill><MediaEnabled.Provider value={props.mediaEnabled}>{content.scenes.map(scene=>{
 const audio=recorded.scenes.find(x=>x.number===scene.number);
 if(props.narrationEnabled&&(!audio||audio.duration_seconds>scene.durationSeconds||audio.cues.map(c=>c.text).join(' ')!==scene.narration))throw new Error('Medium voice/cues are stale. Regenerate and prepare medium narration.');
 const cues:NarrationCue[]=audio?.cues.map(c=>({id:c.id,startSeconds:c.start_seconds,endSeconds:c.end_seconds,text:c.text}))??[];
 return <Sequence key={scene.key} from={Math.round(scene.startSeconds*30)} durationInFrames={Math.round(scene.durationSeconds*30)} name={scene.title}><View scene={scene} cues={cues} motion={props.motion}/>{props.narrationEnabled&&audio&&<Html5Audio src={localAsset(audio.path)}/>}</Sequence>;
 })}</MediaEnabled.Provider></AbsoluteFill>;
};
