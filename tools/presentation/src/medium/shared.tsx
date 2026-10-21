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
 const metrics=[{label:'RTL nonblank lines',max:22749},{label:'RTL files',max:70},{label:'FPGA logic elements',max:67613}];
 return <div aria-label="Project rows, measurement columns" style={{color:ink,fontFamily:'Arial,sans-serif',height:'100%',display:'flex',flexDirection:'column',gap:12}}>
 <div style={{display:'grid',gridTemplateColumns:'280px repeat(3,1fr)',gap:30,fontSize:25,fontWeight:700,paddingBottom:8}}><span>PROJECT</span>{metrics.map(m=><span key={m.label}>{m.label}</span>)}</div>
 {sizes.projects.map(p=><div key={p.project} style={{display:'grid',gridTemplateColumns:'280px repeat(3,1fr)',gap:30,padding:'14px 0',borderTop:`1px solid ${faint}`,alignItems:'center'}}><strong style={{fontSize:28}}>{p.label}</strong>{[p.rtl_nonblank_lines,p.rtl_files,p.fpga_fit.logic_elements].map((value,i)=><div key={metrics[i].label} style={{opacity:metricIndex===0||metricIndex===i+1?1:.8}}><strong style={{fontSize:38,fontVariantNumeric:'tabular-nums'}}>{value.toLocaleString('en-US')}</strong><div style={{height:9,marginTop:8,background:dark?'#34453f':'#d2ded5'}}><div style={{width:`${100*value/metrics[i].max}%`,height:'100%',background:accent}}/></div></div>)}</div>)}
 <div style={{fontSize:20,lineHeight:1.4,color:faint,marginTop:6}}>RTL snapshot: 2026-10-11 · 6749097 · Excludes third-party and shared common code.<br/>FPGA: recorded DE2-115 / EP4CE115F29C7 fits, Oct 6–11. Different revisions and configurations.<br/>File counts are not monotonic. Logic elements are not ASIC gates. No unified complexity score.</div>
 </div>;
};

const architectureLanes:Record<string,{label:string;nodes:string[];note:string}[]>={
 tetris:[{label:'EXECUTION',nodes:['Instruction ROM','Hack CPU','Data / screen RAM'],note:'ALU · A / D registers · PC · control | 2 clocks / instruction'},
 {label:'DISPLAY',nodes:['Screen RAM','VGA controller','Pixels'],note:'Memory-mapped display; PS/2 input and UART/JTAG debug'}],
 mario:[{label:'GAME BOY',nodes:['LR35902 + memory map','PPU: tiles + sprites'],note:'MBC1 mapper · timers / interrupts · VRAM / OAM · sprite DMA'},
 {label:'CUSTOM DISPLAY',nodes:['Writing bank','Ready bank','VGA display bank'],note:'Triple-buffer role handoff adapts Game Boy images to VGA'}],
 doom:[{label:'MEMORY PATH',nodes:['RV32IM + I/D caches','Shared arbiter','SDRAM controller'],note:'6-stage single-issue, in-order | backpressure when memory waits'},
 {label:'ON-CHIP DISPLAY',nodes:['CPU → draw bank','Vblank swap','Scan bank → VGA'],note:'Double framebuffer + palette | no SDRAM scanout traffic'}],
 linux:[{label:'TRANSLATION',nodes:['RV32IMA + CSRs','I/D TLBs + walker','I/D caches'],note:'Single-issue, in-order | Sv32 virtual → physical addresses'},
 {label:'MEMORY SYSTEM',nodes:['Miss / writeback queues','Arbiter + CDC','SDRAM controller'],note:'Load backpressure · queued stores / writebacks · PMON'}]
};
export const ArchitectureFlow:React.FC<{project:string;theme?:'light'|'dark';beat:number}>=({project,theme='light',beat})=>{
 const lanes=architectureLanes[project];if(!lanes)return null;
 const dark=theme==='dark',accent=dark?'#e3c980':'#087f80',ink=dark?'#eee8da':'#173d3b';
 const focus=project==='tetris'?(beat>=3?1:0):project==='mario'?(beat>=2?1:0):project==='doom'?(beat===3?1:0):(beat>=2?1:0);
 return <div className="architecture-flow" style={{color:ink}}><div style={{fontSize:12,letterSpacing:1.8,fontWeight:700,marginBottom:12,color:accent}}>MAIN RTL BLOCKS IN THIS IMPLEMENTATION</div>{lanes.map((lane,index)=><div key={lane.label} style={{marginBottom:16,opacity:index===focus?1:.72}}><div style={{fontSize:12,letterSpacing:1.6,color:accent,marginBottom:7}}>{lane.label}</div><div style={{display:'flex',alignItems:'stretch',gap:8}}>{lane.nodes.map((node,i)=><React.Fragment key={node}><div style={{flex:1,border:`1px solid ${accent}`,padding:'10px 9px',background:dark?'#283031':'#e3eee5',fontSize:20,fontWeight:700,lineHeight:1.15,display:'grid',placeItems:'center',textAlign:'center'}}>{node}</div>{i<lane.nodes.length-1&&<span style={{alignSelf:'center',fontSize:24,color:accent}}>→</span>}</React.Fragment>)}</div><div style={{fontSize:15,lineHeight:1.3,marginTop:7,opacity:.85}}>{lane.note}</div></div>)}</div>;
};
export const ResourceLinks:React.FC<{theme?:'light'|'dark'}>=({theme='dark'})=>{
 const ink=theme==='dark'?'#f2eedf':'#153c35';
 const links=[resources.find(r=>r.label.includes('Hack computer'))!,resources.find(r=>r.label.includes('Volume I '))!,resources.find(r=>r.label.includes('Volume II'))!,resources.find(r=>r.label.includes('Nintendo Game Boy'))!];
 return <div style={{color:ink,fontFamily:'Arial',lineHeight:1.35}}><div style={{fontSize:28,fontWeight:700,marginBottom:16}}>Explore: amichai-bd.github.io/nand2anything/</div><div style={{display:'grid',gridTemplateColumns:'1fr 1fr',gap:'18px 32px'}}>{links.map(r=><div key={r.url}><strong style={{fontSize:23}}>{r.label}</strong><div style={{fontSize:19,overflowWrap:'anywhere'}}>{r.url.replace('https://','')}</div></div>)}</div><div style={{fontSize:18,marginTop:14}}>Hack and RISC-V: official specifications. Nintendo manual: historical Internet Archive copy. Pan Docs linked in accompanying sources.</div></div>;
};

