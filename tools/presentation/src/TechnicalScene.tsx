import React, { createContext, useContext } from "react";
import {
  AbsoluteFill,
  Loop,
  OffthreadVideo,
  Sequence,
  interpolate,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import {
  story,
  fps,
  localAsset,
  type Scene,
  type Clip,
  type SceneProps,
  type NarrationCue,
  cueAt,
  cueStart,
} from "./shared";
import performance from "../data/performance.json";
import projectSize from "../data/project-size.json";
import visualBeats from "../data/visual-beats.json";
import "./style.css";
const Motion = createContext(false);
const Cues = createContext<NarrationCue[]>([]);
const ease = (frame: number, start = 0, duration = 18) => {
  const t = Math.max(0, Math.min(1, (frame - start) / duration));
  return 1 - Math.pow(1 - t, 3);
};
const Flow: React.FC<{ items: string[]; offset?: number }> = ({
  items,
  offset = 0,
}) => {
  const frame = useCurrentFrame();
  const motion = useContext(Motion);
  const cues = useContext(Cues);
  const currentCue = cueAt(cues, frame / fps);
  const spoken = currentCue?.text.toLowerCase() ?? "";
  const aliases: Record<string, string[]> = {
    "Human intent": ["intent", "point"],
    "AI engineering factory": ["factory", "workstreams"],
    "Working FPGA system": ["working system", "fpga systems"],
    "Epic + issue": ["epic", "issues"],
    "Branch + worktree": ["branch", "worktree"],
    "Implement + test": ["author", "tests"],
    "Draft PR + evidence": ["pull request"],
    "Independent review": ["reviewer", "review"],
    "CI gate + merge": ["merge"],
    "Fast CI": ["ci gate", "fast python"],
    "RTL simulation": ["rtl simulation"],
    "FPGA build": ["quartus"],
    "Physical board": ["board validation"],
  };
  const workflowStage = currentCue
    ? (visualBeats.workflow as Record<string, number>)[currentCue.id]
    : undefined;
  const active = currentCue?.id.startsWith("scene-08-")
    ? workflowStage === undefined ? -1 : workflowStage - offset
    : items.findIndex((item) =>
        (aliases[item] ?? [item.toLowerCase()]).some((k) => spoken.includes(k)),
      );
  return (
    <div className="flow">
      {items.map((item, i) => {
        const reveal = motion ? ease(frame, i * 9) : 1;
        return (
          <React.Fragment key={item}>
            <div
              className="flow-node"
              style={{
                opacity: reveal,
                transform: `translateY(${(1 - reveal) * 30}px)`,
                borderColor: motion && i === active ? "#64ddd0" : "#36536b",
                boxShadow:
                  motion && i === active ? "0 0 30px #64ddd022" : "none",
              }}
            >
              <span className="eyebrow">
                {String(i + 1 + offset).padStart(2, "0")}
              </span>
              {item}
            </div>
            {i < items.length - 1 && (
              <span
                className="arrow"
                style={{
                  opacity: motion ? 0.35 + 0.65 * ease(frame, i * 9 + 15) : 1,
                }}
              >
                →
              </span>
            )}
          </React.Fragment>
        );
      })}
      {motion && !cues[0]?.id.startsWith("scene-08-") && (
        <div
          className="flow-packet"
          style={{ left: `${3 + 94 * ((frame % (fps * 6)) / (fps * 6))}%` }}
        />
      )}
    </div>
  );
};

const Opening = () => {
  const frame = useCurrentFrame();
  const motion = useContext(Motion);
  const cues = useContext(Cues);
  const factoryAt = cueStart(cues, ["I call it an AI-driven"], 10.6);
  const projectsAt = cueStart(cues, ["I’ll show four projects"], 30);
  const factory = frame / fps >= factoryAt;
  const projects = frame / fps >= projectsAt;
  return (
    <div className="technical-opening">
      <div className="opening-thesis">
        AI can help build
        <br />
        <em>complete hardware systems.</em>
      </div>
      <p className="opening-subtitle">From human intent to a working FPGA.</p>
      <div
        style={{
          opacity: factory
            ? motion
              ? ease(frame - factoryAt * fps)
              : 1
            : 0.15,
        }}
      >
        <Flow
          items={[
            "Human intent",
            "AI engineering factory",
            "Working FPGA system",
          ]}
        />
      </div>
      <div
        className="opening-system-row"
        style={{
          opacity: projects
            ? motion
              ? ease(frame - projectsAt * fps)
              : 1
            : 0.2,
        }}
      >
        {[
          ["Hack", "Computer + toolchain"],
          ["Game Boy", "Compatibility + pixels"],
          ["RISC-V Doom", "Caches + SDRAM + graphics"],
          ["RISC-V Linux", "Privilege + MMU + a full OS"],
        ].map(([name, detail], i) => (
          <section key={name}>
            <span>0{i + 1}</span>
            <strong>{name}</strong>
            <small>{detail}</small>
          </section>
        ))}
      </div>
      <p className="caution">
        One engineering process. Four different integration challenges.
      </p>
    </div>
  );
};

const Factory = () => {
  const frame = useCurrentFrame();
  const motion = useContext(Motion);
  const cues = useContext(Cues);
  const spoken = cueAt(cues, frame / fps)?.text.toLowerCase() ?? "";
  const labels = [
    "Architecture",
    "RTL + hardware",
    "DV + regression",
    "Software + firmware",
    "FPGA + build",
    "DevOps + CI",
    "Git + GitHub",
    "QA + evidence",
  ];
  return (
    <>
      <Flow
        items={[
          "Human intent",
          "AI engineering factory",
          "Working FPGA system",
        ]}
      />
      <div className="factory-grid">
        {labels.map((name, i) => {
          const reveal = motion ? ease(frame, 20 + i * 10, 24) : 1;
          const words = [
            ["architecture"],
            ["rtl", "hardware"],
            ["dv", "regression", "verification"],
            ["software", "firmware"],
            ["fpga", "build"],
            ["devops", "ci"],
            ["git", "github"],
            ["qa", "evidence"],
          ];
          const active = words[i].some((w) => spoken.includes(w));
          return (
            <div
              className="factory-cell"
              key={name}
              style={{
                opacity: reveal,
                transform: `translateY(${(1 - reveal) * 35}px)`,
                background: motion && active ? "#1d3d50" : "#102236",
              }}
            >
              <span>{String(i + 1).padStart(2, "0")}</span>
              {name}
            </div>
          );
        })}
      </div>
      <div className="factory-loop">
        <span style={{ color: "#e9b45f" }}>↻</span> Shared project state →
        evidence → feedback → next implementation
      </div>
      <p className="caution">
        Chip factory is an engineering metaphor. These demonstrations run on
        FPGAs, not fabricated silicon.
      </p>
    </>
  );
};

const Inventory: React.FC<{ scene: Scene; demoClips: Clip[] }> = ({
  scene,
  demoClips,
}) => {
  const frame = useCurrentFrame();
  const motion = useContext(Motion);
  const cues = useContext(Cues);
  const selections =
    scene.number === 6
      ? [
          [0, 1],
          [1, 2],
          [3, 4],
          [4, 5],
        ]
      : scene.number === 4
        ? [
            [0, 1],
            [1, 2],
            [2, 3],
          ]
        : [
            [0, 1],
            [2, 3],
          ];
  const starts =
    scene.number === 6
      ? [
          0,
          cueStart(cues, ["There are separate"], 17),
          cueStart(cues, ["The system also"], 24),
          cueStart(cues, ["The software work covers"], 39),
        ]
      : scene.number === 4
        ? [
            0,
            cueStart(cues, ["The system also needs"], 8),
            cueStart(cues, ["On the software side"], 22),
          ]
        : [
            0,
            cueStart(
              cues,
              scene.number === 5 ? ["The display"] : ["The software side"],
              scene.durationSeconds / 2,
            ),
          ];
  const pages = selections.length;
  const page = Math.min(
    pages - 1,
    Math.max(
      0,
      starts.reduce((last, t, i) => (frame / fps >= t ? i : last), -1),
    ),
  );
  const pageFrame = frame - starts[page] * fps;
  const groups = selections[page].map((i) => scene.featureGroups[i]);
  const clip =
    scene.number === 4
      ? demoClips[0]
      : scene.number === 5
        ? demoClips[1]
        : scene.number === 6
          ? demoClips[3]
          : undefined;
  const architecture: Record<number, string[]> = {
    3: ["Jack source", "Hack CPU + memory", "Screen → VGA"],
    4: ["LR35902", "PPU + DMA", "Triple buffer → VGA"],
    5: ["RV32IM", "Caches ↔ SDRAM", "Double buffer → VGA"],
    6: ["RV32IMA", "MMU + I/D TLB", "Caches ↔ SDRAM", "Text VGA"],
  };
  return (
    <div className="project-layout">
      <div>
        <div className="feature-pair">
          {groups.map((group, i) => (
            <section
              key={group.title}
              style={{ opacity: motion ? ease(pageFrame, i * 8) : 1 }}
            >
              <h3>{group.title}</h3>
              <ul>
                {group.features.map((feature) => (
                  <li key={feature}>{feature}</li>
                ))}
              </ul>
            </section>
          ))}
        </div>
        <p className="caution">
          Architecture inventory {page + 1} / {pages} · hardware and software
          working together
        </p>
      </div>
      <aside className="project-visual">
        <div
          className="architecture-strip"
          style={scene.number === 3 ? { display: "none" } : {}}
        >
          {architecture[scene.number].map((name, i) => (
            <React.Fragment key={name}>
              <div>{name}</div>
              {i < architecture[scene.number].length - 1 && <span>↓</span>}
            </React.Fragment>
          ))}
        </div>
        {clip ? (
          <div className="project-footage">
            <Loop durationInFrames={Math.round(clip.durationSeconds * fps)}>
              <OffthreadVideo
                muted
                src={localAsset(clip.src)}
                trimBefore={Math.round(clip.trimBeforeSeconds * fps)}
                trimAfter={Math.round(
                  (clip.trimBeforeSeconds + clip.durationSeconds) * fps,
                )}
                style={{ width: "100%", height: "100%", objectFit: "contain" }}
              />
            </Loop>
            <span>FPGA/VGA excerpt · replayed for exposition</span>
          </div>
        ) : (
          <div className="hack-stack">
            <h3>From Jack to pixels</h3>
            {[
              "Jack source",
              "Jack compiler",
              "VM translator",
              "Hack assembler",
              "Hack CPU",
              "Screen memory",
              "FPGA VGA display",
            ].map((name, i) => (
              <React.Fragment key={name}>
                <div
                  style={{
                    opacity: motion ? ease(frame, i * 6) : 1,
                    borderColor: cueAt(cues, frame / fps)
                      ?.text.toLowerCase()
                      .includes(i < 4 ? "software" : "hardware")
                      ? "#64ddd0"
                      : "#36536b",
                  }}
                >
                  <span>{String(i + 1).padStart(2, "0")}</span>
                  {name}
                </div>
                {i < 6 && <b>↓</b>}
              </React.Fragment>
            ))}
            <p>Software translation → instruction execution → visible output</p>
          </div>
        )}
      </aside>
    </div>
  );
};

const Performance = () => {
  const frame = useCurrentFrame();
  const motion = useContext(Motion);
  const cues = useContext(Cues);
  const starts = [
    cueStart(cues, ["Cache geometry"], 12),
    cueStart(cues, ["TLB capacity"], 20),
    cueStart(cues, ["Prefetch and instruction"], 24),
    cueStart(cues, ["Simulation slice FPS"], 40),
  ];
  const page = Math.max(
    -1,
    starts.reduce((last, t, i) => (frame / fps >= t ? i : last), -1),
  );
  const loopAt = cues.find((cue) => cue.id === visualBeats.performance_measure_loop)?.startSeconds ?? 44.775333;
  if (frame / fps >= loopAt)
    return (
      <>
        <div className="callout">PMON turns observations into the next engineering decision.</div>
        <Flow items={["Measure", "Hypothesis", "Change + verify", "Remeasure"]} />
        <div className="performance-cards">
          <section><h3>Observe the bottleneck</h3><p>Performance counters, matched workloads and a recorded baseline.</p></section>
          <section><h3>Validate the next change</h3><p>Check correctness first, then measure the same workload again.</p></section>
        </div>
        <p className="caution">Keep IPC, boot phases, simulation slices and physical-frame FPS as distinct evidence.</p>
      </>
    );
  if (page < 0)
    return (
      <>
        <Flow
          items={["Measure", "Hypothesis", "Change + verify", "Remeasure"]}
        />
        <div className="callout">One system. Several performance views.</div>
        <div className="performance-cards">
          <section>
            <h3>IPC + boot phases</h3>
            <p>Revision-matched simulation workloads</p>
          </section>
          <section>
            <h3>Application FPS</h3>
            <p>Physical board observations, separately recorded</p>
          </section>
        </div>
      </>
    );
  if (page === 3)
    return (
      <>
        <div className="callout">
          Performance has several views.
          <br />
          Microbenchmarks, Linux boot and real applications.
        </div>
        <div className="performance-cards">
          {[
            performance.physical_donut_observations[0],
            performance.physical_donut_observations[
              performance.physical_donut_observations.length - 1
            ],
          ].map((o) => (
            <section key={o.pr}>
              <span className="eyebrow">
                PHYSICAL BOARD OBSERVATION / PR #{o.pr}
              </span>
              <h3>Linux ASCII donut</h3>
              <div className="metric-value">{o.value} FPS</div>
              <p>
                {o.date} · DE2-115 · CPU {o.cpu_mhz} MHz
              </p>
              <small>{o.programmed_source_commit.slice(0, 7)}</small>
            </section>
          ))}
        </div>
        <p className="caution">
          Separate historical observations, not a controlled before/after gain.
          <br />
          Full-frame board FPS must not be confused with simulated 768-point
          slice FPS.
        </p>
      </>
    );
  const prs = page === 0 ? [266, 311] : page === 1 ? [340] : [360, 367, 384];
  const cards = prs
    .map((pr) => performance.milestones.find((m) => m.pr === pr)!)
    .filter(Boolean);
  return (
    <>
      <Flow items={["Measure", "Hypothesis", "Change + verify", "Remeasure"]} />
      <div
        className={`performance-cards ${cards.length === 3 ? "triple" : ""}`}
      >
        {cards.map((m) => {
          const metric =
            m.matched_boot_simulation.find((b) => b.tier === "standard") ??
            m.matched_boot_simulation[0];
          return (
            <section
              key={m.pr}
              style={{
                opacity: motion ? ease(frame - starts[page] * fps, 15) : 1,
                transform: `translateY(${motion ? (1 - ease(frame - starts[page] * fps, 15)) * 20 : 0}px)`,
              }}
            >
              <span className="eyebrow">
                PR #{m.pr} / {metric.tier.toUpperCase()} SIMULATION
              </span>
              <h3>{m.title}</h3>
              <div className="metric-value">
                {metric.before.toFixed(4)} → {metric.after.toFixed(4)}
              </div>
              <p>
                Weighted Linux boot-phase IPC ·{" "}
                {metric.reported_relative_percent > 0 ? "+" : ""}
                {metric.reported_relative_percent}%
              </p>
              <small>
                {metric.before_commit.slice(0, 7)} →{" "}
                {metric.after_commit.slice(0, 7)}
              </small>
              {m.pr === 266 && (
                <p className="caution">
                  Frozen microbenchmarks unchanged; slight D-fill latency
                  tradeoff.
                </p>
              )}
            </section>
          );
        })}
      </div>
      <p className="caution">
        Historical matched pairs, not current-main performance. Different
        baselines: do not add these gains.
        <br />
        IPC, simulation slice FPS, operating clock and physical full-frame FPS
        remain separate evidence tracks.
      </p>
    </>
  );
};

const Demo: React.FC<{ scene: Scene; clips: Clip[] }> = ({ scene, clips }) => (
  <div className="demo">
    <div className="demo-placeholder">
      <span className="eyebrow">FOOTAGE PLACEHOLDER</span>
      <h2>From RTL to a running system</h2>
      <p>Mario · Freedoom · Linux terminal + donut</p>
      <p className="caution">
        Private local media only. No footage is distributed with this package.
      </p>
    </div>
    {clips.map((clip, index) => (
      <Sequence
        key={index}
        from={Math.round(clip.offsetSeconds * fps)}
        durationInFrames={Math.round(clip.durationSeconds * fps)}
      >
        <OffthreadVideo
          muted
          src={localAsset(clip.src)}
          trimBefore={Math.round(clip.trimBeforeSeconds * fps)}
          style={{
            width: "100%",
            height: "100%",
            objectFit: "contain",
            background: "#080f1d",
          }}
        />
        <div className="clip-caption">
          {clip.label} · Physical FPGA/VGA footage
        </div>
      </Sequence>
    ))}
    {!clips.length && (
      <div className="demo-slots">
        {scene.demoClips?.map((clip) => (
          <div key={clip.project}>
            <strong>{clip.project}</strong>
            <span>{clip.durationSeconds} seconds</span>
            <small>{clip.status}</small>
          </div>
        ))}
      </div>
    )}
  </div>
);

const Closing = () => {
  const frame = useCurrentFrame();
  const motion = useContext(Motion);
  const cues = useContext(Cues);
  const projectsAt = cueStart(cues, ["These four projects"], 9);
  const questionAt = cueStart(cues, ["next question"], 35);
  const progress = motion ? ease(frame - projectsAt * fps, 0, 25) : 1;
  return (
    <>
      <div className="technical-closing-grid">
        <div className="closing-thesis">
          AI can make building
          <br />
          <em>complete hardware systems</em>
          <br />
          more achievable.
          <p>
            Clear intent. Autonomous execution.
            <br />
            Verification, review and measured improvement.
          </p>
        </div>
        {frame / fps >= questionAt ? (
          <div className="closing-links">
            <span>EXPLORE THE PUBLIC SHOWCASE</span>
            <strong>amichai-bd.github.io/<br />nand2anything/</strong>
            <p>Architectures, demonstrations and engineering evidence.</p>
            <small>Source repository · access required</small>
            <div>github.com/amichai-bd/nand2anything</div>
          </div>
        ) : (
        <div
          className="source-size-chart"
          style={{ opacity: frame / fps >= projectsAt ? progress : 0.15 }}
        >
          <h3>Four systems, growing source scope</h3>
          <p>Project RTL · nonblank source lines</p>
          {projectSize.projects.map((p) => (
            <div className="source-size-row" key={p.project}>
              <div>
                <strong>{p.label}</strong>
                <span>{(p.rtl_nonblank_lines / 1000).toFixed(1)}k</span>
              </div>
              <div className="source-size-track">
                <i
                  style={{
                    width: `${((100 * p.rtl_nonblank_lines) / 22749) * progress}%`,
                  }}
                />
              </div>
            </div>
          ))}
          <small>
            2026-10-11 snapshot · 6749097
            <br />
            Third-party and shared common code excluded.
            <br />
            Source size, not chip area or quality.
          </small>
        </div>
        )}
      </div>
      {frame / fps >= questionAt ? (
        <div className="closing-question">
          How far can this engineering process scale?
        </div>
      ) : (
        <Flow items={["Hack", "Game Boy", "RISC-V Doom", "RISC-V Linux"]} />
      )}
    </>
  );
};

const SceneView: React.FC<SceneProps> = ({
  scene,
  motion,
  clips,
  demoClips = [],
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const opacity = motion && scene.number !== 1
    ? interpolate(frame, [0, Math.round(fps * 0.4)], [0, 1], {
        extrapolateRight: "clamp",
      })
    : 1;
  let content: React.ReactNode;
  if (scene.number === 1) content = <Opening />;
  else if (scene.number === 2) content = <Factory />;
  else if (scene.number >= 3 && scene.number <= 6)
    content = <Inventory scene={scene} demoClips={demoClips} />;
  else if (scene.number === 7) content = <Demo scene={scene} clips={clips} />;
  else if (scene.number === 8)
    content = (
      <>
        <Flow
          items={["Epic + issue", "Branch + worktree", "Implement + test"]}
        />
        <Flow
          offset={3}
          items={[
            "Draft PR + evidence",
            "Independent review",
            "CI gate + merge",
          ]}
        />
        <div className="callout">
          AI orchestrates bounded work. The owner sets intent.
          <br />
          Authors run tests; reviewers audit recorded evidence.
        </div>
      </>
    );
  else if (scene.number === 9) content = <Performance />;
  else if (scene.number === 10)
    content = (
      <>
        <Flow
          items={["Fast CI", "RTL simulation", "FPGA build", "Physical board"]}
        />
        <div className="callout">
          Different questions. Different evidence.
          <br />
          Every claim belongs to a revision and configuration.
        </div>
      </>
    );
  else content = <Closing />;
  return (
    <AbsoluteFill className="slide">
      <div className="grid-bg" />
      <div className="slide-content" style={{ opacity }}>
        <header>
          <span className="eyebrow">NAND2ANYTHING / ENGINEERING FACTORY</span>
          <span className="index">
            {String(scene.number).padStart(2, "0")} / {story.scenes.length}
          </span>
        </header>
        <h1>{scene.title}</h1>
        {content}
        <footer>
          <span>
            {
              [
                "From intent to a working FPGA system",
                "Connected engineering workstreams, shared feedback",
                "Logic, language tools and an application form one system",
                "Compatibility depends on interfaces and timing",
                "Memory, display and application integration",
                "Observe bottlenecks, then test the next hypothesis",
                "Physical FPGA systems, running real software",
                "Bounded work, traceable revisions, recorded evidence",
                "Separate workloads and baselines, not a cumulative speedup",
                "Every claim belongs to a revision and configuration",
                "Scale the engineering process, not just code generation",
              ][scene.number - 1]
            }
          </span>
          <span>{scene.timing}</span>
        </footer>
      </div>
      <div
        className="progress"
        style={{
          width: `${100 * Math.min(frame / (scene.durationSeconds * fps), 1)}%`,
        }}
      />
    </AbsoluteFill>
  );
};

export const TechnicalScene: React.FC<SceneProps> = (props) => (
  <Motion.Provider value={props.motion}>
    <Cues.Provider value={props.cues ?? []}>
      <div className="technical-root">
        <SceneView {...props} />
      </div>
    </Cues.Provider>
  </Motion.Provider>
);
