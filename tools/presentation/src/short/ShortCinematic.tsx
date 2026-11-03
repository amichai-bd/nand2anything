import React from 'react';
import {AbsoluteFill, interpolate, useCurrentFrame, useVideoConfig} from 'remotion';
import {Footage, ShortSceneProps, useBeat} from './shared';
import './ShortCinematic.css';

const projectNames = ['Hack', 'Game Boy', 'RV32IM', 'RV32IMA'];
const projectKeys = ['tetris', 'mario', 'doom', 'linux'];

/** Narration is the edit clock; no guessed word-level timing or periodic page cycling. */
export const ShortCinematic: React.FC<ShortSceneProps> = ({scene, cues, motion}) => {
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
  return (
    <AbsoluteFill className={`short-cinematic short-cinematic--${scene.key} ${wide ? 'short-cinematic--wide' : ''}`}>
      <div className="sc-film"><Footage scene={scene} caption={wide}/></div>
      <div className="sc-film-shade"/>
      <div className="sc-grain"/>
      <header className="sc-masthead"><strong>nand2anything</strong><span>AI ENGINEERS · REAL FPGA SYSTEMS</span><b>{String(scene.number).padStart(2, '0')} / 08</b></header>
      <div className="sc-content">
        <div className="sc-eyebrow"><i/>{scene.title}</div>
        <h1>{scene.headline}</h1>
        <div className="sc-rule"/>
        <div className="sc-beat" style={{opacity: 0.5 + entrance * 0.5, transform: `translateY(${(1 - entrance) * 14}px)`}}>
          <span className="sc-beat-number">{String(active + 1).padStart(2, '0')}</span>
          <h2>{beat}</h2>
        </div>
        {scene.key === 'factory' && <div className="sc-process"><span>INTENT</span><i>→</i><strong>AI ENGINEERING</strong><i>→</i><span>FPGA SYSTEM</span></div>}
        {scene.key === 'closing' && <div className="sc-cta"><small>EXPLORE THE FACTORY</small><strong>amichai-bd.github.io/<br/>nand2anything/</strong></div>}
      </div>
      {!wide && <div className="sc-film-caption"><i/><span>{scene.clip.label}</span><b>RECORDED FPGA / VGA DEMONSTRATION</b></div>}
      {project >= 0 && <div className="sc-project-rail">{projectNames.map((name, i) => <div key={name} className={i === project ? 'is-current' : ''}><span>0{i+1}</span><strong>{name}</strong></div>)}</div>}
      {features.length > 0 && <div className="sc-features"><span className="sc-features-label">{scene.key === 'workflow' ? 'THE ENGINEERING LOOP' : scene.key === 'factory' ? 'ONE CONNECTED OPERATION' : 'SYSTEM AT A GLANCE'}</span><div>{features.map((feature, i) => <span key={`${i}-${feature}`}><i/>{feature}</span>)}</div></div>}
      <footer className="sc-footer"><span>{wide ? scene.clip.label : 'FROM INTENT TO WORKING SYSTEMS'}</span><span>Hardware + software · demonstrated on FPGA</span></footer>
    </AbsoluteFill>
  );
};
