import React from 'react';
import {AbsoluteFill, Composition, Html5Audio, OffthreadVideo, Sequence, interpolate, registerRoot, staticFile, useCurrentFrame, useVideoConfig} from 'remotion';
import story from '../data/story.json';
import performance from '../data/performance.json';
import './style.css';

type Scene = typeof story.scenes[number];
type Clip = {src: string; offsetSeconds: number; durationSeconds: number; trimBeforeSeconds: number; label: string};
type Narration = {src: string; durationSeconds: number};
export type Props = {motion: boolean; narration: Record<string, Narration>; clips: Record<string, Clip[]>};
const defaults: Props = {motion: false, narration: {}, clips: {}};
const fps = 30;
const totalSeconds = story.scenes.reduce((sum, s) => sum + s.durationSeconds, 0);

function localAsset(src: string): string {
  if (!src || src.startsWith('/') || src.includes('..') || src.includes(':') || src.includes('\\')) {
    throw new Error('Media must be a relative file beneath tools/presentation/public');
  }
  return staticFile(src);
}

function validateProps(props: Props) {
  for (const [id, item] of Object.entries(props.narration)) {
    const scene = story.scenes.find(s => String(s.number) === id);
    if (!scene || !Number.isFinite(item.durationSeconds) || item.durationSeconds <= 0 || item.durationSeconds > scene.durationSeconds) {
      throw new Error(`Narration ${id} is invalid or longer than its scene; adjust timing, never silently truncate.`);
    }
    localAsset(item.src);
  }
  for (const [id, clips] of Object.entries(props.clips)) {
    const scene = story.scenes.find(s => String(s.number) === id);
    if (!scene || scene.number !== 7) throw new Error('Footage is supported in demo scene 7 only.');
    let end = 0;
    for (const clip of [...clips].sort((a,b) => a.offsetSeconds - b.offsetSeconds)) {
      if (![clip.offsetSeconds, clip.durationSeconds, clip.trimBeforeSeconds].every(Number.isFinite) || clip.offsetSeconds < end || clip.durationSeconds <= 0 || clip.trimBeforeSeconds < 0 || clip.offsetSeconds + clip.durationSeconds > scene.durationSeconds) throw new Error('Clips overlap or exceed the demo scene.');
      localAsset(clip.src); end = clip.offsetSeconds + clip.durationSeconds;
    }
  }
}

const Flow: React.FC<{items: string[]}> = ({items}) => <div className="flow">{items.map((item,i) => <React.Fragment key={item}><div className="flow-node"><span className="eyebrow">{String(i+1).padStart(2,'0')}</span>{item}</div>{i < items.length - 1 && <span className="arrow">→</span>}</React.Fragment>)}</div>;

const Factory = () => <><Flow items={['Human intent','AI engineering factory','Working FPGA system']}/><div className="factory-grid">{['Architecture','RTL + hardware','DV + regression','Software + firmware','FPGA + build','DevOps + CI','Git + GitHub','QA + evidence'].map((name,i)=><div className="factory-cell" key={name}><span>{String(i+1).padStart(2,'0')}</span>{name}</div>)}</div><p className="caution">Chip factory is an engineering metaphor. These demonstrations run on FPGAs, not fabricated silicon.</p></>;

const Inventory: React.FC<{scene: Scene}> = ({scene}) => {
  const frame = useCurrentFrame();
  const pages = scene.featureGroups.length > 4 ? 2 : 1;
  const page = Math.min(pages-1, Math.floor(frame/(scene.durationSeconds*fps/pages)));
  const groups = pages > 1 ? scene.featureGroups.slice(page*3,page*3+3) : scene.featureGroups;
  return <><div className={'features '+(pages>1?'six':'four')}>{groups.map(group => <section key={group.title}><h3>{group.title}</h3><ul>{group.features.map(feature=><li key={feature}>{feature}</li>)}</ul></section>)}</div>{pages>1&&<p className="caution">Feature inventory {page+1} / {pages} · CPU and memory, then integration and observability</p>}</>;
};

const Performance = () => {
  const frame=useCurrentFrame();
  const page=Math.min(2,Math.floor(frame/(20*fps)));
  const cards=performance.milestones.filter(m=>m.matched_boot_simulation.length).slice(page*2,page*2+2);
  return <><Flow items={['Measure','Hypothesis','Change + verify','Remeasure']}/><div className="performance-cards">{cards.map(m=>{const metric=m.matched_boot_simulation.find(b=>b.tier==='standard')??m.matched_boot_simulation[0]; return <section key={m.pr}><span className="eyebrow">PR #{m.pr} / {metric.tier.toUpperCase()} SIMULATION</span><h3>{m.title}</h3><div className="metric-value">{metric.before.toFixed(4)} → {metric.after.toFixed(4)}</div><p>Weighted Linux boot-phase IPC · {metric.reported_relative_percent>0?'+':''}{metric.reported_relative_percent}%</p><small>{metric.before_commit.slice(0,7)} → {metric.after_commit.slice(0,7)}</small></section>})}</div><p className="caution">Historical matched pairs, not current-main performance. Different baselines: do not add these gains.<br/>IPC, simulation slice FPS, operating clock and physical full-frame FPS remain separate evidence tracks.</p></>;
};

const Demo: React.FC<{scene: Scene; clips: Clip[]}> = ({scene,clips}) => <div className="demo"><div className="demo-placeholder"><span className="eyebrow">FOOTAGE PLACEHOLDER</span><h2>From RTL to a running system</h2><p>Mario · Freedoom · Linux terminal + donut</p><p className="caution">Private local media only. No footage is distributed with this package.</p></div>{clips.map((clip,index)=><Sequence key={index} from={Math.round(clip.offsetSeconds*fps)} durationInFrames={Math.round(clip.durationSeconds*fps)}><OffthreadVideo muted src={localAsset(clip.src)} trimBefore={Math.round(clip.trimBeforeSeconds*fps)} style={{width:'100%',height:'100%',objectFit:'contain',background:'#080f1d'}}/><div className="clip-caption">{clip.label} · Physical FPGA/VGA footage</div></Sequence>)}{!clips.length && <div className="demo-slots">{scene.demoClips?.map(clip=><div key={clip.project}><strong>{clip.project}</strong><span>{clip.durationSeconds} seconds</span><small>{clip.status}</small></div>)}</div>}</div>;

const SceneView: React.FC<{scene: Scene; motion: boolean; clips: Clip[]}> = ({scene,motion,clips}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const opacity = motion ? interpolate(frame,[0,Math.round(fps*.4)],[0,1],{extrapolateRight:'clamp'}) : 1;
  let content: React.ReactNode;
  if (scene.number===1 || scene.number===2) content=<Factory/>;
  else if (scene.number>=3 && scene.number<=6) content=<Inventory scene={scene}/>;
  else if (scene.number===7) content=<Demo scene={scene} clips={clips}/>;
  else if (scene.number===8) content=<><Flow items={['Epic + issue','Branch + worktree','Implement + test']}/><Flow items={['Draft PR + evidence','Independent review','CI gate + merge']}/><div className="callout">AI orchestrates bounded work. The owner sets intent.<br/>Authors run tests; reviewers audit recorded evidence.</div></>;
  else if (scene.number===9) content=<Performance/>;
  else if (scene.number===10) content=<><Flow items={['Fast CI','RTL simulation','FPGA build','Physical board']}/><div className="callout">Different questions. Different evidence.<br/>Every claim belongs to a revision and configuration.</div></>;
  else content=<><div className="closing">AI can make building<br/><em>complete hardware systems</em><br/>more achievable.</div><Flow items={['Hack','Game Boy','RISC-V Doom','RISC-V Linux']}/></>;
  return <AbsoluteFill className="slide"><div className="grid-bg"/><div className="slide-content" style={{opacity}}><header><span className="eyebrow">NAND2ANYTHING / ENGINEERING FACTORY</span><span className="index">{String(scene.number).padStart(2,'0')} / {story.scenes.length}</span></header><h1>{scene.title}</h1>{content}<footer><span>{scene.number>=3&&scene.number<=6?'Selected highlights narrated; full inventory shown.':'Story and style review • no final voice generated'}</span><span>{scene.timing}</span></footer></div><div className="progress" style={{width:`${100*Math.min(frame/(scene.durationSeconds*fps),1)}%`}}/></AbsoluteFill>;
};

export const FactoryVideo: React.FC<Props> = (props) => {
  validateProps(props);
  let cursor = 0;
  return <AbsoluteFill>{story.scenes.map(scene => {const from=cursor; cursor+=Math.round(scene.durationSeconds*fps); const audio=props.narration[String(scene.number)]; return <Sequence key={scene.number} from={from} durationInFrames={Math.round(scene.durationSeconds*fps)} name={scene.title}><SceneView scene={scene} motion={props.motion} clips={props.clips[String(scene.number)]??[]}/>{audio&&<Html5Audio src={localAsset(audio.src)}/>}</Sequence>;})}</AbsoluteFill>;
};
registerRoot(() => <Composition id="Factory" component={FactoryVideo} durationInFrames={Math.round(totalSeconds*fps)} fps={fps} width={1920} height={1080} defaultProps={defaults}/>);
