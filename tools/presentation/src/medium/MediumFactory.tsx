import React from 'react';
import {AbsoluteFill, interpolate, useCurrentFrame, useVideoConfig} from 'remotion';
import {Footage, useBeat, ComplexityChart, ResourceLinks, ArchitectureFlow, type MediumSceneProps} from './shared';
import './MediumFactory.css';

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

export const MediumFactory: React.FC<MediumSceneProps> = ({scene,cues,motion}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const beat = useBeat(cues);
  const current = Math.max(0,beat);
  const f = motion ? frame : 0;
  const intro = scene.key === 'hook';
  const factory = scene.key === 'factory';
  const workflow = scene.key === 'workflow';
  const closing = scene.key === 'closing';
  const complexity = scene.key === 'complexity';
  const tetris = scene.key === 'tetris';
  const project = ['tetris','mario','doom','linux'].indexOf(scene.key);
  const reveal = motion ? interpolate(frame,[0,15],[0.92,1],{extrapolateRight:'clamp'}) : 1;
  const beatText = scene.beats[Math.min(current,scene.beats.length-1)] || scene.headline;
  const featureText = (cues[current]?.text || '').toLowerCase();
  return <AbsoluteFill className={`medium-factory sf-${scene.key}`}>
    <div className="sf-background-grid"/>
    <div className="sf-topline"><span><i/> nand2anything <b>/</b> THE CHIP FACTORY</span><span>REAL SYSTEMS. REAL HARDWARE.</span></div>
    <header className="sf-header">
      <div><div className="sf-kicker">{intro ? 'INTENT IN. WORKING HARDWARE OUT.' : factory ? 'MEET THE ENGINEERING TEAM' : workflow ? 'AUTONOMY WITH ENGINEERING DISCIPLINE' : closing ? 'THE NEXT QUESTION' : complexity ? 'FOUR SYSTEMS / THREE MEASUREMENTS' : `PRODUCTION LINE ${String(project+1).padStart(2,'0')}`}</div><h1>{scene.title}</h1></div>
      <div className="sf-chapter"><strong>{String(scene.number).padStart(2,'0')}</strong><span>/ 09</span></div>
    </header>
    {!(factory || workflow || complexity || closing) ? <main className={`sf-main ${complexity ? "sf-comparison-layout" : ""}`} style={{opacity: reveal}}>
      <section className="sf-screen-column">
        <div className="sf-monitor-top"><span><i/> {tetris ? "NAND2TETRIS / PROJECT MEDIA" : "FPGA / VGA"}</span><span>{tetris ? "REPOSITORY IMAGES + ANIMATION" : "RECORDED HARDWARE DEMONSTRATION"}</span></div>
        <div className="sf-monitor"><Footage scene={scene}/><div className="sf-monitor-corner sf-corner-one"/><div className="sf-monitor-corner sf-corner-two"/></div>
        <div className="sf-monitor-label"><span>{project >= 0 ? 'Architecture → implementation → integration' : 'Engineering intent → working system'}</span><b>{tetris ? "FROM THE REPOSITORY ↗" : "ON THE BOARD ↗"}</b></div>
        <div className="sf-project-track">{projectLabels.map((p,i)=><div key={p} className={project === i ? 'sf-current-project' : ''}><span>{String(i+1).padStart(2,'0')}</span>{p}{i < 3 && <b>→</b>}</div>)}</div>
      </section>
      <section className="sf-story-column">
        {complexity ? <><div className="sf-headline">{scene.headline}</div><div className="sf-comparison-chart"><ComplexityChart/></div><div className="sf-comparison-beat">{beatText}</div></> : <>
        <div className="sf-headline">{scene.headline}</div>
        {(intro || factory) && <div className="sf-engineers">{roles.map((role,i)=><div key={role}><Engineer index={i} active={factory} frame={f}/><span>{role}</span></div>)}</div>}
        {intro && current >= 2 && <div className="sf-ownership"><strong>100% AI-generated</strong><b>project-authored code</b><p>Upstream software and specifications are credited to their original authors.</p></div>}
        {project >= 0 && <ArchitectureFlow project={scene.key} beat={current}/>}
        <div className={`sf-features ${scene.features.length > 8 ? 'sf-features-dense' : ''}`}>{scene.features.map((feature,i)=>{
          const wordMatch = feature.toLowerCase().split(/\s+|\//).filter(w=>w.length>3).some(w=>featureText.includes(w));
          return <div key={feature} className={`sf-feature ${wordMatch ? 'sf-feature-focus' : ''}`}><i>{workflow ? String(i+1).padStart(2,'0') : '＋'}</i><span>{feature}</span></div>;
        })}</div>
        <div className="sf-beat"><span className="sf-beat-mark"/><div><span className="sf-beat-label">{workflow ? 'THE WORKFLOW' : closing ? 'BUILD WHAT COMES NEXT' : 'THE ENGINEERING IDEA'}</span><p key={beatText}>{beatText}</p></div></div>
        {closing && <div className="sf-resource-panel"><ResourceLinks/></div>}
        </>}
      </section>
    </main> : <main className={`sf-diagram-main ${complexity ? 'sf-chart-only' : ''}`}>
      <div className="sf-diagram-headline">{scene.headline}</div>
      {factory && <>
        <div className="sf-factory-endpoints"><span>HUMAN INTENT <b>→</b></span><strong>THE AI ENGINEERING FACTORY</strong><span><b>→</b> WORKING SYSTEM</span></div>
        <div className="sf-factory-grid">{['Architecture','Hardware / RTL','Software','DV / verification','FPGA / builds','DevOps / Git','CI / regression','Review / QA'].map((role,i)=><div key={role} className={current === 0 || (current === 2 && i >= 5) ? 'sf-station-on' : ''}><Engineer index={i} active={current === 0 || (current === 2 && i >= 5)} frame={f}/><strong>{role}</strong><span>{['Define the interfaces','Implement the machine','Make the platform useful','Check the behavior','Run on real hardware','Make work reproducible','Catch regressions','Audit the evidence'][i]}</span></div>)}</div>
        <div className="sf-feedback-loop">↶ MEASURE · FIND FAILURES · IMPROVE · VERIFY ↶</div>
      </>}
      {workflow && <><div className="sf-workflow-line">{['Epic + issue','Branch + worktree','Implement + test','Pull request + evidence','Independent review','Checks + merge'].map((step,i)=><div key={step} className={([[0,1],[2,3],[4,5],[0],[2]][current] ?? []).includes(i) ? 'sf-flow-on' : ''}><span>{String(i+1).padStart(2,'0')}</span><strong>{step}</strong>{i < 5 && <b>→</b>}</div>)}</div><div className="sf-workflow-roles"><article><b>AUTHOR</b><p>Implement and test the exact change.</p></article><article><b>REVIEWER</b><p>Independently audit the change and evidence.</p></article><article><b>CONTINUOUS FEEDBACK</b><p>Bugs and measurements become the next bounded issue.</p></article></div><div className="sf-feedback-loop">Fresh changes require fresh evidence. ↶</div></>}
      {complexity && <div className="sf-full-chart"><ComplexityChart theme="light"/></div>}
      {closing && <><div className="sf-future-row">{['Hack','Game Boy','RISC-V / Doom','RISC-V / Linux','Bigger systems'].map((name,i)=><div key={name}><div className="sf-future-chip" style={{width:100+i*26,height:100+i*26}}>{Array.from({length:Math.min(16,(i+1)*3)},(_,j)=><i key={j}/>)}</div><strong>{name}</strong></div>)}</div><div className="sf-future-note">Conceptual progression, not a chip-area or resource-utilization comparison.</div><div className="sf-closing-links"><ResourceLinks theme="light"/></div></>}
      <div className="sf-diagram-beat"><span/>{beatText}</div>
    </main>}
    {!closing && <Belt frame={f} active={factory ? 1 : project > 0 ? 5 : workflow ? ([-1,2,3,0,3][current] ?? -1) : intro ? ([0,1,-1,-1][current] ?? -1) : -1}/>}
    <footer><span>AI-powered engineering · from intent to implementation</span><span>{closing ? 'An engineering factory, not a one-shot prompt.' : 'Hardware + software + verification + integration'}</span></footer>
    <div className="sf-progress" style={{width:`${Math.min(100,frame/(scene.durationSeconds*fps)*100)}%`}}/>
  </AbsoluteFill>;

};

