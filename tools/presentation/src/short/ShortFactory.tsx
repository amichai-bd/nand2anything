import React from 'react';
import {AbsoluteFill, interpolate, useCurrentFrame, useVideoConfig} from 'remotion';
import {Footage, useBeat, type ShortSceneProps} from './shared';
import './ShortFactory.css';

const flow = ['INTENT', 'AI ENGINEERS', 'IMPLEMENT', 'VERIFY', 'BUILD', 'REAL FPGA'];
const roles = ['HW / RTL', 'SOFTWARE', 'DV / QA', 'FPGA', 'DEVOPS / CI'];
const projectLabels = ['Hack', 'Game Boy', 'RV32IM', 'RV32IMA / Linux'];

function Engineer({index, active, frame}: {index:number; active:boolean; frame:number}) {
  const arm = Math.sin(frame / 16 + index) * 9;
  return <svg viewBox="0 0 110 100" aria-hidden="true">
    <path d="M55 12V3M49 3h12" stroke="currentColor" strokeWidth="3" fill="none"/>
    <rect x="25" y="15" width="60" height="39" rx="10" fill={active ? '#087f80' : '#e6efeb'} stroke="currentColor" strokeWidth="3"/>
    <circle cx="43" cy="33" r="4" fill={active ? '#fffdf4' : 'currentColor'}/><circle cx="67" cy="33" r="4" fill={active ? '#fffdf4' : 'currentColor'}/>
    <path d="M45 44h20" stroke={active ? '#fffdf4' : 'currentColor'} strokeWidth="3"/>
    <path d="M36 58h38l7 29H29z" fill="#fffdf4" stroke="currentColor" strokeWidth="3"/>
    <circle cx="55" cy="71" r="5" fill="#e9a04a"/>
    <g transform={`rotate(${arm} 29 61)`}><path d="M29 61L14 74l-7-9" stroke="currentColor" strokeWidth="4" fill="none"/></g>
    <g transform={`rotate(${-arm} 81 61)`}><path d="M81 61l15 13 7-9" stroke="currentColor" strokeWidth="4" fill="none"/></g>
    <path d="M39 88v8m32-8v8" stroke="currentColor" strokeWidth="4"/>
  </svg>;
}

function Belt({frame, active}: {frame:number; active:number}) {
  return <div className="sf-belt">
    <div className="sf-belt-track" style={{backgroundPositionX: frame * 1.7}}/>
    {flow.map((label, i) => <div className={`sf-step ${i === active ? 'sf-step-active' : ''}`} key={label}>
      <span className="sf-step-node">{i === 1 ? 'AI' : String(i+1).padStart(2,'0')}</span><b>{label}</b>
    </div>)}
    <div className="sf-moving-chip" style={{left: `${((frame / 5) % 96) + 1}%`}}><i/><i/><i/></div>
  </div>;
}

export const ShortFactory: React.FC<ShortSceneProps> = ({scene,cues,motion}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const beat = useBeat(cues);
  const current = Math.max(0,beat);
  const f = motion ? frame : 0;
  const intro = scene.key === 'hook';
  const factory = scene.key === 'factory';
  const workflow = scene.key === 'workflow';
  const closing = scene.key === 'closing';
  const project = ['tetris','mario','doom','linux'].indexOf(scene.key);
  const reveal = motion ? interpolate(frame,[0,15],[0.92,1],{extrapolateRight:'clamp'}) : 1;
  const beatText = scene.beats[Math.min(current,scene.beats.length-1)] || scene.headline;
  const featureText = (cues[current]?.text || '').toLowerCase();
  return <AbsoluteFill className={`short-factory sf-${scene.key}`}>
    <div className="sf-background-grid"/>
    <div className="sf-topline"><span><i/> nand2anything <b>/</b> THE CHIP FACTORY</span><span>REAL SYSTEMS. REAL HARDWARE.</span></div>
    <header className="sf-header">
      <div><div className="sf-kicker">{intro ? 'INTENT IN. WORKING HARDWARE OUT.' : factory ? 'MEET THE ENGINEERING TEAM' : workflow ? 'AUTONOMY WITH ENGINEERING DISCIPLINE' : closing ? 'THE NEXT QUESTION' : `PRODUCTION LINE ${String(project+1).padStart(2,'0')}`}</div><h1>{scene.title}</h1></div>
      <div className="sf-chapter"><strong>{String(scene.number).padStart(2,'0')}</strong><span>/ 08</span></div>
    </header>
    <main className="sf-main" style={{opacity: reveal}}>
      <section className="sf-screen-column">
        <div className="sf-monitor-top"><span><i/> FPGA / VGA</span><span>RECORDED HARDWARE DEMONSTRATION</span></div>
        <div className="sf-monitor"><Footage scene={scene}/><div className="sf-monitor-corner sf-corner-one"/><div className="sf-monitor-corner sf-corner-two"/></div>
        <div className="sf-monitor-label"><span>{project >= 0 ? 'Architecture → implementation → integration' : 'Engineering intent → working system'}</span><b>ON THE BOARD ↗</b></div>
        <div className="sf-project-track">{projectLabels.map((p,i)=><div key={p} className={project === i ? 'sf-current-project' : ''}><span>{String(i+1).padStart(2,'0')}</span>{p}{i < 3 && <b>→</b>}</div>)}</div>
      </section>
      <section className="sf-story-column">
        <div className="sf-headline">{scene.headline}</div>
        {(intro || factory || closing) && <div className="sf-engineers">{roles.map((role,i)=><div key={role}><Engineer index={i} active={factory} frame={f}/><span>{role}</span></div>)}</div>}
        <div className={`sf-features ${scene.features.length > 8 ? 'sf-features-dense' : ''}`}>{scene.features.map((feature,i)=>{
          const wordMatch = feature.toLowerCase().split(/\s+|\//).filter(w=>w.length>3).some(w=>featureText.includes(w));
          return <div key={feature} className={`sf-feature ${wordMatch ? 'sf-feature-focus' : ''}`}><i>{workflow ? String(i+1).padStart(2,'0') : '＋'}</i><span>{feature}</span></div>;
        })}</div>
        <div className="sf-beat"><span className="sf-beat-mark"/><div><span className="sf-beat-label">{workflow ? 'THE WORKFLOW' : closing ? 'BUILD WHAT COMES NEXT' : 'THE ENGINEERING IDEA'}</span><p key={beatText}>{beatText}</p></div></div>
        {closing && <div className="sf-showcase"><span>EXPLORE THE FACTORY</span><b>amichai-bd.github.io/nand2anything/</b></div>}
      </section>
    </main>
    <Belt frame={f} active={factory ? 1 : project >= 0 ? 5 : workflow ? ([1,-1,2,3,0][current] ?? 0) : intro ? ([0,1,5][current] ?? 5) : -1}/>
    <footer><span>AI-powered engineering · from intent to implementation</span><span>{closing ? 'An engineering factory, not a one-shot prompt.' : 'Hardware + software + verification + integration'}</span></footer>
    <div className="sf-progress" style={{width:`${Math.min(100,frame/(scene.durationSeconds*fps)*100)}%`}}/>
  </AbsoluteFill>;

};
