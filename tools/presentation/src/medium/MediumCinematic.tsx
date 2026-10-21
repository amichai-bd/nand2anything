import React from 'react';
import {AbsoluteFill, interpolate, useCurrentFrame, useVideoConfig} from 'remotion';
import {Footage, MediumSceneProps, useBeat, ComplexityChart, ResourceLinks, ArchitectureFlow} from './shared';
import './MediumCinematic.css';

const projectNames = ['Hack', 'Game Boy', 'RV32IM', 'RV32IMA'];
const projectKeys = ['tetris', 'mario', 'doom', 'linux'];

/** Narration is the edit clock; no guessed word-level timing or periodic page cycling. */
export const MediumCinematic: React.FC<MediumSceneProps> = ({scene, cues, motion}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const active = Math.max(0, useBeat(cues));
  const cue = cues[active];
  const age = Math.max(0, frame - (cue?.startSeconds ?? 0) * fps);
  const entrance = motion ? interpolate(age, [0, 10], [0, 1], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'}) : 1;
  const beat = scene.beats[Math.min(active, Math.max(0, scene.beats.length - 1))] || scene.headline;
  const project = projectKeys.indexOf(scene.key);
  const wide = scene.key === 'hook' || scene.key === 'closing';
  const features = scene.features;
  const complexity = scene.key === 'complexity';
  const hasFootage = project >= 0 || scene.key === 'hook';
  const ownerClaim = scene.key === 'hook' && active >= 2;
  return (
    <AbsoluteFill className={`medium-cinematic medium-cinematic--${scene.key} ${wide ? 'medium-cinematic--wide' : ''}`}>
      {hasFootage && <div className="sc-film"><Footage scene={scene} caption={wide}/></div>}
      <div className="sc-film-shade"/>
      <div className="sc-grain"/>
      <header className="sc-masthead"><strong>nand2anything</strong><span>AI ENGINEERS · REAL FPGA SYSTEMS</span><b>{String(scene.number).padStart(2, '0')} / 09</b></header>
      <div className="sc-content">
        <div className="sc-eyebrow"><i/>{scene.title}</div>
        <h1>{ownerClaim ? '100% AI-generated project code.' : scene.headline}</h1>
        {ownerClaim && <div className="sc-owner-note">Project-authored code · creator-reported<br/>Upstream software and specifications credited separately.</div>}
        <div className="sc-rule"/>
        <div className="sc-beat" style={{opacity: 0.5 + entrance * 0.5, transform: `translateY(${(1 - entrance) * 14}px)`}}>
          <span className="sc-beat-number">{String(active + 1).padStart(2, '0')}</span>
          <h2>{beat}</h2>
        </div>
        {project >= 0 && <ArchitectureFlow project={scene.key} theme="dark" beat={active}/>}
        {scene.key === 'factory' && <div className="sc-process"><span>INTENT</span><i>→</i><strong>AI ENGINEERING</strong><i>→</i><span>FPGA SYSTEM</span></div>}

      </div>
      {scene.key === 'factory' && <div className="sc-factory-map">
        <div className="sc-map-label">INTENT → SPECIFICATIONS → WORKING SYSTEM</div>
        <div className="sc-discipline-grid">{['ARCHITECTURE', 'HARDWARE', 'RTL', 'SOFTWARE', 'DESIGN VERIFICATION', 'FPGA', 'DEVOPS', 'CI + BUILD', 'QA + REGRESSION'].map((name, i) => <div key={name}><span>{String(i + 1).padStart(2, '0')}</span><strong>{name}</strong><i/></div>)}</div>
        <div className="sc-map-center">AI engineering team<span>Shared specifications · shared evidence · coordinated work</span></div>
        <div className={`sc-feedback ${active >= 2 ? 'is-emphasized' : ''}`}>↶ Tests, builds, review and measurements feed the next change</div>
      </div>}
      {scene.key === 'workflow' && <div className="sc-workflow-map">
        {['Epic + issue', 'Branch + worktree', 'Implement + test', 'PR + evidence', 'Independent review', 'Merge'].map((name, i) => <div key={name} className={(active === 0 && i < 2) || (active === 1 && (i === 2 || i === 3)) || (active === 2 && i >= 4) ? 'is-emphasized' : ''}><span>{String(i + 1).padStart(2, '0')}</span><strong>{name}</strong><small>{['Bound the task', 'Isolate each writer', 'Author verifies the change', 'Make results inspectable', 'Check this exact revision', 'Integrate accepted work'][i]}</small></div>)}
        <div className={`sc-workflow-loop ${active >= 3 ? 'is-emphasized' : ''}`}><strong>↶ Feedback becomes the next issue</strong><span>{active >= 4 ? 'NEW REVISION → FRESH CHECKS + FRESH REVIEW' : 'Failures · review findings · measurements'}</span></div>
      </div>}
      {complexity && <div className="sc-complexity-chart"><ComplexityChart theme="dark"/></div>}
      {scene.key === 'closing' && <div className="sc-resource-links"><ResourceLinks theme="dark"/></div>}
      {hasFootage && !wide && <div className="sc-film-caption"><i/><span>{scene.clip.label}</span><b>{scene.key === 'tetris' ? 'REPOSITORY PROJECT MEDIA' : 'RECORDED FPGA / VGA DEMONSTRATION'}</b></div>}
      {project >= 0 && <div className="sc-project-rail">{projectNames.map((name, i) => <div key={name} className={i === project ? 'is-current' : ''}><span>0{i+1}</span><strong>{name}</strong></div>)}</div>}
      {features.length > 0 && !complexity && scene.key !== 'closing' && <div className="sc-features"><span className="sc-features-label">{scene.key === 'workflow' ? 'THE ENGINEERING LOOP' : scene.key === 'factory' ? 'ONE CONNECTED OPERATION' : project >= 0 ? 'MAIN RTL BLOCKS + PLATFORM INTEGRATION' : 'SYSTEM AT A GLANCE'}</span><div>{features.map((feature, i) => <span key={`${i}-${feature}`}><i/>{feature}</span>)}</div></div>}
      <footer className="sc-footer"><span>{scene.key === 'hook' ? scene.clip.label : 'FROM INTENT TO WORKING SYSTEMS'}</span><span>Hardware + software · demonstrated on FPGA</span></footer>
    </AbsoluteFill>
  );
};

