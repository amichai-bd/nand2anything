import React, {createContext,useContext} from 'react';
import {OffthreadVideo, useCurrentFrame, useVideoConfig} from 'remotion';
import content from '../../data/short-story.json';
import {localAsset, type NarrationCue} from '../shared';
export {content};
export const MediaEnabled=createContext(false);
export type ShortScene = (typeof content.scenes)[number];
export type ShortSceneProps = {scene:ShortScene; cues:NarrationCue[]; motion:boolean};
export function useBeat(cues:NarrationCue[]) {
 const frame=useCurrentFrame();const {fps}=useVideoConfig();
 return Math.max(0,cues.filter(c=>frame/fps>=c.startSeconds).length-1);
}
export const Footage:React.FC<{scene:ShortScene;caption?:boolean}>=({scene,caption=true})=>{
 const {fps}=useVideoConfig();const enabled=useContext(MediaEnabled);
 if(!enabled)return <div style={{height:'100%',display:'grid',placeItems:'center',background:'#172326',color:'#fff'}}>Local FPGA footage · add authorized media to preview</div>;
 return <div style={{position:'relative',width:'100%',height:'100%',overflow:'hidden',background:'#0a1012'}}>
 <OffthreadVideo src={localAsset(scene.clip.src)} muted startFrom={Math.round(scene.clip.trimBeforeSeconds*fps)} style={{width:'100%',height:'100%',objectFit:'contain',...(scene.key==='tetris'?{transform:'scale(1.8)',transformOrigin:'50% 0%'}:{})}}/>
 {caption&&<div style={{position:'absolute',bottom:0,left:0,right:0,padding:'12px 18px',background:'rgba(0,0,0,.82)',color:'#fff',fontFamily:'Arial,sans-serif',fontSize:18,lineHeight:1.3}}>{scene.clip.label}</div>}
 </div>;
};
