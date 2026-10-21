import React, {createContext,useContext} from 'react';
import {OffthreadVideo, useCurrentFrame, useVideoConfig} from 'remotion';
import content from '../../data/medium-story.json';
import {localAsset, type NarrationCue} from '../shared';
export {content};
export const MediaEnabled=createContext(false);
export type MediumScene = (typeof content.scenes)[number];
export type MediumSceneProps = {scene:MediumScene; cues:NarrationCue[]; motion:boolean};
export function useBeat(cues:NarrationCue[]) {
 const frame=useCurrentFrame();const {fps}=useVideoConfig();
 return Math.max(0,cues.filter(c=>frame/fps>=c.startSeconds).length-1);
}
export const Footage:React.FC<{scene:MediumScene;caption?:boolean}>=({scene,caption=true})=>{
 const {fps}=useVideoConfig();const enabled=useContext(MediaEnabled);
 if(!enabled)return <div style={{height:'100%',display:'grid',placeItems:'center',background:'#172326',color:'#fff'}}>Local FPGA footage · add authorized media to preview</div>;
 return <div style={{position:'relative',width:'100%',height:'100%',overflow:'hidden',background:'#0a1012'}}>
 <OffthreadVideo src={localAsset(scene.clip.src)} muted startFrom={Math.round(scene.clip.trimBeforeSeconds*fps)} style={{width:'100%',height:'100%',objectFit:'contain'}}/>
 {caption&&<div style={{position:'absolute',bottom:0,left:0,right:0,padding:'12px 18px',background:'rgba(0,0,0,.82)',color:'#fff',fontFamily:'Arial,sans-serif',fontSize:18,lineHeight:1.3}}>{scene.clip.label}</div>}
 </div>;
};

import sizes from '../../data/complexity-evidence.json';
import resources from '../../data/architecture-resources.json';
export const ComplexityChart:React.FC<{theme?:'light'|'dark';metricIndex?:number}>=({theme='dark',metricIndex=0})=>{
 const dark=theme==='dark';const ink=dark?'#f3efdf':'#142d2c';const faint=dark?'#aebbb5':'#5a6c68';const accent=dark?'#e3c980':'#12806d';
 return <div style={{color:ink,fontFamily:'Arial,sans-serif',height:'100%',display:'flex',flexDirection:'column',gap:18}}>
 <div style={{display:'grid',gridTemplateColumns:'230px repeat(4,1fr)',gap:18,fontSize:25,fontWeight:700}}><span>MEASURE</span>{sizes.projects.map(p=><span key={p.project}>{p.label}</span>)}</div>
 {[{label:'RTL nonblank lines',max:22749,values:sizes.projects.map(p=>p.rtl_nonblank_lines)},{label:'RTL files',max:70,values:sizes.projects.map(p=>p.rtl_files)},{label:'FPGA logic elements',max:67613,values:sizes.projects.map(p=>p.fpga_fit.logic_elements)}].map((row,i)=><div key={row.label} style={{display:'grid',gridTemplateColumns:'230px repeat(4,1fr)',gap:18,padding:'20px 0',borderTop:`1px solid ${faint}`,opacity:metricIndex===0||metricIndex===i+1?1:.8}}><span style={{fontSize:25}}>{row.label}</span>{row.values.map((v,j)=><div key={j}><strong style={{fontSize:40}}>{v.toLocaleString('en-US')}</strong><div style={{height:10,marginTop:10,background:dark?'#34453f':'#d2ded5'}}><div style={{width:`${100*v/row.max}%`,height:'100%',background:accent}}/></div></div>)}</div>)}
 <div style={{fontSize:20,lineHeight:1.4,color:faint}}>RTL snapshot: 2026-10-11 · 6749097 · Excludes third-party and shared common code.<br/>FPGA: recorded DE2-115 / EP4CE115F29C7 fits, Oct 6–11. Different revisions and configurations.<br/>File counts are not monotonic. Logic elements are not ASIC gates. No unified complexity score.</div>
 </div>;
};
export const ResourceLinks:React.FC<{theme?:'light'|'dark'}>=({theme='dark'})=>{
 const ink=theme==='dark'?'#f2eedf':'#153c35';
 const links=[resources.find(r=>r.label.includes('Hack computer'))!,resources.find(r=>r.label.includes('Volume I '))!,resources.find(r=>r.label.includes('Volume II'))!,resources.find(r=>r.label.includes('Nintendo Game Boy'))!];
 return <div style={{color:ink,fontFamily:'Arial',lineHeight:1.35}}><div style={{fontSize:28,fontWeight:700,marginBottom:16}}>Explore: amichai-bd.github.io/nand2anything/</div><div style={{display:'grid',gridTemplateColumns:'1fr 1fr',gap:'18px 32px'}}>{links.map(r=><div key={r.url}><strong style={{fontSize:23}}>{r.label}</strong><div style={{fontSize:19,overflowWrap:'anywhere'}}>{r.url.replace('https://','')}</div></div>)}</div><div style={{fontSize:18,marginTop:14}}>Hack and RISC-V: official specifications. Nintendo manual: historical Internet Archive copy. Pan Docs linked in accompanying sources.</div></div>;
};
