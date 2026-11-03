import React, { createContext, useContext } from "react";
import {
  AbsoluteFill,
  OffthreadVideo,
  Sequence,
  interpolate,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import {
  localAsset,
  cueStart,
  type NarrationCue,
  type Clip,
  type Scene,
  type SceneProps,
} from "../shared";
import performance from "../../data/performance.json";
import projectSize from "../../data/project-size.json";
import "./CinematicScene.css";

const Cues = createContext<NarrationCue[]>([]);
const stageAt = (seconds: number, starts: number[]) =>
  Math.max(0, starts.filter((s) => seconds >= s).length - 1);
const clamp = (v: number) => Math.max(0, Math.min(1, v));
const reveal = (f: number, start = 0, length = 24) =>
  1 - Math.pow(1 - clamp((f - start) / length), 3);
const projects = [
  {
    name: "TETRIS",
    isa: "Hack",
    label: "The whole small stack",
    scope: "Language → instructions → pixels",
    color: "#d8c6a2",
  },
  {
    name: "MARIO",
    isa: "Game Boy",
    label: "Compatibility is a system problem",
    scope: "CPU · PPU · banking · timing",
    color: "#b7ceb5",
  },
  {
    name: "DOOM",
    isa: "RV32IM",
    label: "Memory becomes architecture",
    scope: "Caches · SDRAM · double buffering",
    color: "#d19a79",
  },
  {
    name: "LINUX",
    isa: "RV32IMA",
    label: "A platform for an operating system",
    scope: "Privilege · translation · observability",
    color: "#a6c8db",
  },
];
const steps = [
  "Intent",
  "Architecture",
  "RTL + software",
  "Verification",
  "FPGA + build",
  "CI + regression",
];
const clipFor = (number: number, clips: Clip[]) =>
  number === 4
    ? clips[0]
    : number === 5
      ? clips[1]
      : number === 6
        ? (clips[3] ?? clips[2])
        : undefined;

const Footage: React.FC<{
  clip?: Clip;
  frame: number;
  fps: number;
  label?: string;
  slow?: boolean;
}> = ({ clip, frame, fps, label, slow = false }) => {
  const span = clip ? Math.max(1, Math.floor(clip.durationSeconds * fps)) : 1;
  // Reset only at an explicit edit boundary. Never stretch gameplay to imply measured FPS.
  const segment = Math.floor(frame / span);
  return (
    <div className="cine-footage">
      {clip ? (
        <Sequence key={segment} from={segment * span} durationInFrames={span}>
          <OffthreadVideo
            muted
            src={localAsset(clip.src)}
            trimBefore={Math.round(clip.trimBeforeSeconds * fps)}
            style={{ width: "100%", height: "100%", objectFit: "contain" }}
          />
        </Sequence>
      ) : (
        <div className="cine-no-media">
          <span>0101</span>
          <i />
          <b>RTL → FPGA</b>
          <small>Source-only preview · add local footage</small>
        </div>
      )}
      <div className="cine-vignette" />
      {label && (
        <div className="cine-footage-tag">
          <i />
          {label}
        </div>
      )}
    </div>
  );
};

const Trace: React.FC<{ frame: number; motion: boolean }> = ({
  frame,
  motion,
}) => (
  <svg
    className="cine-traces"
    viewBox="0 0 1920 1080"
    preserveAspectRatio="none"
  >
    <defs>
      <linearGradient id="cineTrace">
        <stop stopColor="#d8c6a2" stopOpacity="0" />
        <stop offset=".5" stopColor="#d8c6a2" stopOpacity=".45" />
        <stop offset="1" stopColor="#d8c6a2" stopOpacity="0" />
      </linearGradient>
    </defs>
    {[0, 1, 2, 3, 4, 5].map((i) => (
      <path
        key={i}
        d={`M ${-300 + i * 160} 1080 L ${200 + i * 160} 580 L ${200 + i * 160} 300 L ${500 + i * 160} 0`}
        fill="none"
        stroke="url(#cineTrace)"
        strokeWidth="1.5"
        strokeDasharray="8 28"
        strokeDashoffset={motion ? -frame * 0.45 : 0}
      />
    ))}
  </svg>
);

const Opening: React.FC<{
  frame: number;
  fps: number;
  motion: boolean;
  demoClips: Clip[];
  scene: Scene;
}> = ({ frame, fps, motion, demoClips, scene }) => {
  const cues = useContext(Cues);
  const seconds = frame / fps;
  const factoryAt = cueStart(cues, ["I call it"], 10.6);
  const featuresAt = cueStart(cues, ["hardware, RTL"], 16.47);
  const nameAt = cueStart(cues, ["exploring that"], 7.3);
  const systemAt = cueStart(cues, ["The goal"], 26.2);
  const projectsAt = cueStart(cues, ["four projects"], 30.4);
  const section = Math.min(
    3,
    Math.max(0, Math.floor((seconds - projectsAt) / 2)),
  );
  const phase = stageAt(seconds, [0, factoryAt, systemAt, projectsAt]);
  const clip = [
    demoClips[3] ?? demoClips[2],
    demoClips[0],
    demoClips[1],
    demoClips[2],
  ][section];
  return (
    <>
      <div className="cine-opening-media">
        <Footage clip={clip} frame={frame} fps={fps} />
      </div>
      <div className="cine-opening-shade" />
      <div className="cine-opening-content">
        <div className="cine-kicker">A PERSONAL ENGINEERING EXPERIMENT</div>
        <h1
          key={phase}
          style={{
            opacity:
              motion && phase > 0
                ? reveal(
                    frame,
                    [0, factoryAt, systemAt, projectsAt][phase] * fps,
                    16,
                  )
                : 1,
          }}
        >
          <span>
            {
              [
                "AI can build hardware.",
                "A whole engineering operation.",
                "From intent.",
                "Four working systems.",
              ][phase]
            }
          </span>
          <br />
          <em>
            {
              [
                "More achievable than ever.",
                "Not just code generation.",
                "To a working system.",
                "One evolving factory.",
              ][phase]
            }
          </em>
        </h1>
        <p
          className="cine-lede"
          style={{ opacity: motion ? reveal(frame, nameAt * fps) : 1 }}
        >
          nand2anything
        </p>
        <div
          className="cine-subtitle"
          style={{ opacity: motion ? reveal(frame, factoryAt * fps) : 1 }}
        >
          An AI-driven engineering factory.
        </div>
        <div
          className="cine-capabilities"
          style={{
            opacity: motion ? reveal(frame, featuresAt * fps) : 1,
            transform: `translateY(${motion ? (1 - reveal(frame, featuresAt * fps)) * 12 : 0}px)`,
          }}
        >
          HARDWARE / SOFTWARE / VERIFICATION / FPGA / DEVOPS
        </div>
        <div
          className="cine-project-strip"
          style={{ opacity: motion ? reveal(frame, projectsAt * fps, 20) : 1 }}
        >
          {projects.map((p, i) => (
            <div
              key={p.name}
              className={i === section ? "is-active" : ""}
              style={{ opacity: motion ? reveal(frame, i * 10 + 20) : 1 }}
            >
              <span>{String(i + 1).padStart(2, "0")}</span>
              <strong>{p.name}</strong>
              <small>{p.isa}</small>
            </div>
          ))}
        </div>
      </div>
      <div className="cine-corner-note">
        Actual FPGA footage · not a silicon-fabrication claim
      </div>
    </>
  );
};

const Factory: React.FC<{ frame: number; fps: number; motion: boolean }> = ({
  frame,
  fps,
  motion,
}) => {
  const cues = useContext(Cues);
  const seconds = frame / fps;
  const starts = [
    0,
    cueStart(cues, ["Architecture defines"], 4),
    cueStart(cues, ["RTL and software"], 7),
    cueStart(cues, ["DV, QA"], 11),
    cueStart(cues, ["Build and FPGA"], 15),
    cueStart(cues, ["Git, GitHub"], 20),
  ];
  const phase = Math.min(5, stageAt(seconds, starts));
  const positions = [
    [180, 40],
    [650, 40],
    [1120, 40],
    [1120, 370],
    [650, 370],
    [180, 370],
  ];
  const feedbackAt = cueStart(cues, ["feedback goes"], 20);
  const feedback = seconds >= feedbackAt;
  const packet = motion ? (seconds % 2) / 2 : 0.5;
  const origin = positions[phase];
  const px = origin[0] + 150 + (770 - origin[0] - 150) * packet;
  const py = origin[1] + 85 + (290 - origin[1] - 85) * packet;
  return (
    <>
      <div className="cine-chapter-heading">
        <span className="cine-kicker">THE FACTORY IS THE ENTIRE OPERATION</span>
        <h1>
          One system.
          <br />
          <em>Many engineering disciplines.</em>
        </h1>
      </div>
      <div className="cine-network">
        <svg viewBox="0 0 1540 600">
          <path
            d="M330 125 H1270 V455 H330 V125"
            fill="none"
            stroke="#d8c6a22b"
            strokeWidth="2"
          />
          {positions.map(([x, y], i) => (
            <path
              key={i}
              d={`M${x + 150} ${y + 85} L770 290`}
              stroke="#d8c6a21c"
              fill="none"
            />
          ))}
          <circle
            cx={px}
            cy={py}
            r="5"
            fill="#d8c6a2"
            opacity={motion ? 0.8 : 0}
          />
          {feedback && (
            <path
              d="M330 125 H1270 V455 H330 V125"
              fill="none"
              stroke="#b7ceb5"
              strokeWidth="3"
              strokeDasharray="30 120"
              strokeDashoffset={motion ? -frame * 1.5 : 0}
              opacity=".7"
            />
          )}
          <circle
            cx="770"
            cy="290"
            r="60"
            stroke={feedback ? "#b7ceb5" : "#d8c6a255"}
            fill="#181b1d"
          />
          <circle
            cx="770"
            cy="290"
            r="70"
            stroke="#d8c6a21a"
            fill="none"
            strokeDasharray="2 7"
            transform={`rotate(${motion ? frame * 0.2 : 0} 770 290)`}
          />
          <text
            x="770"
            y="283"
            textAnchor="middle"
            fill="#eee5d6"
            fontSize="20"
          >
            SHARED
          </text>
          <text
            x="770"
            y="308"
            textAnchor="middle"
            fill="#d8c6a2"
            fontSize="20"
          >
            EVIDENCE
          </text>
        </svg>
        {steps.map((s, i) => (
          <div
            key={s}
            className={"cine-network-node " + (i === phase ? "is-active" : "")}
            style={{
              left: positions[i][0],
              top: positions[i][1],
              opacity: motion ? reveal(frame, 15 + i * 12) : 1,
            }}
          >
            <small>{String(i + 1).padStart(2, "0")}</small>
            <strong>{s}</strong>
            <span>
              {
                [
                  "Owner sets direction",
                  "Interfaces + constraints",
                  "Hardware + firmware",
                  "DV + QA + tests",
                  "Fit + timing + bring-up",
                  "GitHub + reproducibility",
                ][i]
              }
            </span>
          </div>
        ))}
      </div>
      <div
        className="cine-bottom-thesis"
        style={{ color: feedback ? "#d8c6a2" : "#c4ccc5" }}
      >
        Evidence feeds back into architecture, implementation and the next task.
      </div>
    </>
  );
};

const HackStack: React.FC<{ frame: number; fps: number; motion: boolean }> = ({
  frame,
  fps,
  motion,
}) => {
  const layers = [
    "Jack source",
    "Compiler + VM translator",
    "Hack instructions",
    "CPU + memory",
    "VGA pixels",
  ];
  const cues = useContext(Cues);
  const seconds = frame / fps;
  const softwareAt = cueStart(cues, ["The software side"], 13);
  const endToEnd = seconds >= cueStart(cues, ["That gives me"], 23);
  const active =
    seconds >= softwareAt
      ? 1
      : seconds >= cueStart(cues, ["The hardware"], 4)
        ? 3
        : 0;
  return (
    <div className="cine-hack-stack">
      {layers.map((l, i) => (
        <React.Fragment key={l}>
          <div
            className={active === i || endToEnd ? "is-active" : ""}
            style={{ opacity: motion ? reveal(frame, i * 10) : 1 }}
          >
            <span>0{i + 1}</span>
            <strong>{l}</strong>
          </div>
          {i < layers.length - 1 && <i>↓</i>}
        </React.Fragment>
      ))}
    </div>
  );
};

const Project: React.FC<{
  scene: Scene;
  frame: number;
  fps: number;
  motion: boolean;
  demoClips: Clip[];
}> = ({ scene, frame, fps, motion, demoClips }) => {
  const cues = useContext(Cues);
  const seconds = frame / fps;
  const p = projects[scene.number - 3];
  // Page boundaries follow spoken ideas. Adjacent pages intentionally overlap
  // so a multi-domain sentence never hides the block it is explaining.
  const inventoryPages =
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
          cueStart(cues, ["There are separate"], 16),
          cueStart(cues, ["The system also includes"], 24),
          cueStart(cues, ["The software work covers"], 39),
        ]
      : scene.number === 4
        ? [
            0,
            cueStart(cues, ["The system also needs"], 9),
            cueStart(cues, ["On the software side"], 25),
          ]
        : [
            0,
            cueStart(
              cues,
              scene.number === 3 ? ["The software side"] : ["The display uses"],
              scene.number === 3 ? 13 : 12,
            ),
          ];
  const pages = inventoryPages.length;
  const page = Math.min(pages - 1, stageAt(seconds, starts));
  const local = frame - starts[page] * fps;
  const groups = inventoryPages[page].map((i) => scene.featureGroups[i]);
  return (
    <>
      <div className="cine-project-top">
        <span className="cine-kicker">
          0{scene.number - 2} / FOUR WORKING SYSTEMS
        </span>
        <div className="cine-project-name">nand2{p.name.toLowerCase()}</div>
        <h1>{p.label}</h1>
      </div>
      <div className="cine-project-layout">
        <div
          className="cine-project-visual"
          style={{ "--project-accent": p.color } as React.CSSProperties}
        >
          <div className="cine-architecture">{p.isa}</div>
          <div className="cine-architecture-sub">{p.scope}</div>
          <div className="cine-project-screen">
            {scene.number === 3 ? (
              <HackStack frame={frame} fps={fps} motion={motion} />
            ) : (
              <Footage
                clip={clipFor(scene.number, demoClips)}
                frame={frame}
                fps={fps}
                label="ACTUAL FPGA / VGA FOOTAGE"
              />
            )}
          </div>
          <div className="cine-project-lineage">
            {scene.number === 3
              ? "Jack → machine code → pixels"
              : scene.number === 4
                ? "Existing games · no audio output"
                : scene.number === 5
                  ? "Bare metal · upstream DoomGeneric / Freedoom"
                  : "Custom platform · upstream OpenSBI / Linux"}
          </div>
        </div>
        <div className="cine-project-inventory" key={page}>
          <div className="cine-inventory-header">
            <span>HARDWARE + SOFTWARE</span>
            <span>
              DETAIL {page + 1} / {pages}
            </span>
          </div>
          {groups.map((g, i) => (
            <section
              key={g.title}
              style={{
                opacity: motion ? reveal(local, i * 10, 18) : 1,
                transform: `translateY(${motion ? (1 - reveal(local, i * 10, 18)) * 18 : 0}px)`,
              }}
            >
              <h3>{g.title}</h3>
              <ul>
                {g.features.map((f) => (
                  <li key={f}>{f}</li>
                ))}
              </ul>
            </section>
          ))}
          <div className="cine-page-dots">
            {Array.from({ length: pages }, (_, i) => (
              <i key={i} className={i === page ? "active" : ""} />
            ))}
          </div>
        </div>
      </div>
    </>
  );
};

const Demo: React.FC<{
  scene: Scene;
  frame: number;
  fps: number;
  clips: Clip[];
}> = ({ scene, frame, fps, clips }) => {
  const selected = clips.find(
    (c) =>
      frame >= c.offsetSeconds * fps &&
      frame < (c.offsetSeconds + c.durationSeconds) * fps,
  );
  const n = selected ? clips.indexOf(selected) : 0;
  return (
    <>
      <div className="cine-full-demo">
        <div className="cine-no-media">
          <b>From RTL to a running system</b>
          <small>
            Local footage appears when a media manifest is supplied.
          </small>
        </div>
        {clips.map((clip, i) => (
          <Sequence
            key={i}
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
                background: "#080a0b",
              }}
            />
          </Sequence>
        ))}
      </div>
      <div className="cine-demo-header">
        <span className="cine-kicker">THE HARDWARE IS REAL</span>
        <h1>Running on an FPGA.</h1>
      </div>
      <div className="cine-demo-caption">
        <i />
        <span>{selected?.label ?? "Mario · Freedoom · Linux"}</span>
        <small>Recorded FPGA / VGA demonstration</small>
      </div>
      <div className="cine-demo-progress">
        {clips.map((c, i) => (
          <div key={i} style={{ flex: c.durationSeconds }}>
            <i
              style={{
                width: `${clamp((frame / fps - c.offsetSeconds) / c.durationSeconds) * 100}%`,
              }}
            />
          </div>
        ))}
      </div>
    </>
  );
};

const Workflow: React.FC<{
  frame: number;
  fps: number;
  motion: boolean;
  scene: Scene;
}> = ({ frame, fps, motion, scene }) => {
  const cues = useContext(Cues);
  const labels = [
    "EPIC + ISSUE",
    "BRANCH + WORKTREE",
    "IMPLEMENT + TEST",
    "DRAFT PR + EVIDENCE",
    "INDEPENDENT REVIEW",
    "CI GATE + MERGE",
  ];
  const starts = [
    0,
    cueStart(cues, ["Firstmate"], 9),
    cueStart(cues, ["The author"], 20),
    cueStart(cues, ["pull request with evidence"], 27),
    cueStart(cues, ["A separate reviewer"], 30),
    cueStart(cues, ["Once findings"], 38),
  ];
  const phase = Math.min(5, stageAt(frame / fps, starts));
  return (
    <>
      <div className="cine-chapter-heading">
        <span className="cine-kicker">
          AUTONOMOUS DOES NOT MEAN UNSTRUCTURED
        </span>
        <h1>
          Intent becomes
          <br />
          <em>traceable progress.</em>
        </h1>
      </div>
      <div className="cine-git-flow">
        <svg viewBox="0 0 1660 180">
          <path
            d="M60 90 H1600"
            stroke="#d8c6a233"
            strokeWidth="3"
            fill="none"
          />
          <path
            d="M340 90 C380 90 380 30 430 30 H700 C760 30 760 90 810 90"
            stroke="#a6c8db55"
            strokeWidth="3"
            fill="none"
          />
          <path
            d="M340 90 C380 90 380 150 430 150 H700 C760 150 760 90 810 90"
            stroke="#a6c8db55"
            strokeWidth="3"
            fill="none"
          />
          {labels.map((_, i) => (
            <circle
              key={i}
              cx={60 + i * 300}
              cy="90"
              r={phase === i ? 13 : 8}
              fill={i <= phase ? "#d8c6a2" : "#343838"}
            />
          ))}
          <path
            d="M1260 100 C1260 220 720 220 720 110"
            fill="none"
            stroke="#b7ceb54f"
            strokeDasharray="5 8"
            strokeWidth="2"
          />
        </svg>
        <div className="cine-workflow-labels">
          {labels.map((l, i) => (
            <div key={l} className={i === phase ? "is-active" : ""}>
              <span>0{i + 1}</span>
              <strong>{l}</strong>
            </div>
          ))}
        </div>
      </div>
      <div className="cine-workflow-callout">
        <span>
          {
            [
              "Bounded scope. Acceptance criteria. Dependencies.",
              "Parallel work gets isolated working directories.",
              "The author tests, diagnoses failures and fixes them.",
              "The pull request carries revision-specific evidence.",
              "Review the exact head. Audit evidence; do not rerun tests.",
              "Resolve findings. Pass gates. Verify integration.",
            ][phase]
          }
        </span>
      </div>
      <div className="cine-bottom-thesis">
        Owner sets direction · Firstmate orchestrates · Authors implement ·
        Reviewers audit
      </div>
    </>
  );
};

const Performance: React.FC<{
  frame: number;
  fps: number;
  motion: boolean;
  scene: Scene;
}> = ({ frame, fps, motion, scene }) => {
  const cues = useContext(Cues);
  const seconds = frame / fps;
  const starts = [
    0,
    cueStart(cues, ["Cache geometry"], 13),
    cueStart(cues, ["Branch prediction reduced"], 17),
    cueStart(cues, ["TLB capacity"], 20),
    cueStart(cues, ["Prefetch and instruction"], 24),
    cueStart(cues, ["not to add"], 33),
    cueStart(cues, ["Simulation slice FPS"], 42),
    cueStart(cues, ["PMON and performance"], 48),
  ];
  const phase = stageAt(seconds, starts);
  const t = motion ? reveal(frame - starts[phase] * fps, 0, 16) : 1;
  const prs =
    phase === 1
      ? [266]
      : phase === 2
        ? [311]
        : phase === 3
          ? [340]
          : [384, 360, 367];
  const selected = [266, 311, 340, 384, 360, 367].map(
    (pr) => performance.milestones.find((m) => m.pr === pr)!,
  );
  const descriptors = [
    "Cache capacity",
    "Branch prediction",
    "TLB capacity",
    "Instruction supply",
    "SDRAM width",
    "Memory clock",
  ];
  return (
    <>
      <div className="cine-chapter-heading">
        <span className="cine-kicker">MEASURE. CHANGE. VERIFY. REMEASURE.</span>
        <h1>
          Performance has
          <br />
          <em>more than one dimension.</em>
        </h1>
      </div>
      {phase === 0 ? (
        <div className="cine-dimension-grid">
          {["IPC", "Boot phases", "Cached workloads", "Frames / second"].map(
            (x, i) => (
              <div
                key={x}
                style={{ opacity: motion ? reveal(frame, i * 15 + 30) : 1 }}
              >
                <span>0{i + 1}</span>
                <strong>{x}</strong>
                <small>One view of the system</small>
              </div>
            ),
          )}
        </div>
      ) : phase <= 4 ? (
        <div className="cine-evidence-focus is-dashboard">
          <div className="cine-dashboard-label">
            Linux boot IPC · separate matched comparisons
          </div>
          {selected.map((m) => {
            const v =
              m.matched_boot_simulation.find((v) => v.tier === "standard") ??
              m.matched_boot_simulation[0];
            return (
              <section
                key={m.pr}
                className={prs.includes(m.pr) ? "is-active" : ""}
              >
                <div className="cine-metric-context">
                  PR #{m.pr} · {v.tier.toUpperCase()} SIMULATION
                </div>
                <h3>{m.title}</h3>
                <div className="cine-metric-pair">
                  <span>{v.before.toFixed(4)}</span>
                  <i>→</i>
                  <strong>{v.after.toFixed(4)}</strong>
                </div>
                <div className="cine-metric-label">
                  WEIGHTED LINUX BOOT-PHASE IPC
                </div>
                <div className="cine-metric-gain">
                  +{v.reported_relative_percent}% <span>matched pair</span>
                </div>
                <small>
                  {v.before_commit.slice(0, 7)} → {v.after_commit.slice(0, 7)}
                </small>
              </section>
            );
          })}
        </div>
      ) : phase === 5 ? (
        <div className="cine-perf-principle" style={{ opacity: t }}>
          <span className="cine-kicker">THE BASELINE MATTERS</span>
          <strong>
            Do not add
            <br />
            these percentages.
          </strong>
          <p>
            Each result belongs to its own workload,
            <br />
            revisions and configuration.
          </p>
        </div>
      ) : phase === 6 ? (
        <div
          className="cine-perf-principle is-comparison"
          style={{ opacity: t }}
        >
          <div>
            <span>SIMULATION</span>
            <strong>Slice FPS</strong>
            <p>A bounded workload</p>
          </div>
          <i>≠</i>
          <div>
            <span>PHYSICAL BOARD</span>
            <strong>Full-frame FPS</strong>
            <p>The complete application</p>
            <small>
              Linux donut:{" "}
              {
                performance.physical_donut_observations[
                  performance.physical_donut_observations.length - 1
                ].value
              }{" "}
              FPS · DE2-115 / 25 MHz
              <br />
              Historical PR #384 observation, not a matched gain
            </small>
          </div>
        </div>
      ) : (
        <div className="cine-measure-loop" style={{ opacity: t }}>
          {[
            "Measure",
            "Find bottleneck",
            "Implement",
            "Check correctness",
            "Remeasure",
          ].map((x, i) => (
            <React.Fragment key={x}>
              <div>
                <span>0{i + 1}</span>
                <strong>{x}</strong>
              </div>
              {i < 4 && <i>→</i>}
            </React.Fragment>
          ))}
        </div>
      )}
      <div className="cine-metric-caveat">
        Historical source-linked evidence, not current-main performance or a
        cumulative speedup.
        <br />
        <span>
          {phase === 1
            ? "Cache tradeoff: frozen microbenchmarks unchanged; slightly higher D-fill latency."
            : descriptors.join(" · ")}
        </span>
      </div>
    </>
  );
};

const Evidence: React.FC<{ frame: number; fps: number; scene: Scene }> = ({
  frame,
  fps,
  scene,
}) => {
  const types = [
    [
      "FAST CI",
      "Python + static checks",
      "Does this change satisfy fast repository gates?",
    ],
    [
      "RTL SIMULATION",
      "Behavior + regression",
      "Does the implementation behave correctly under test?",
    ],
    [
      "FPGA BUILD",
      "Fit + timing",
      "Can the design be implemented at this configuration?",
    ],
    [
      "PHYSICAL BOARD",
      "Observed system behavior",
      "Does the programmed revision work on the board?",
    ],
  ];
  const cues = useContext(Cues);
  const seconds = frame / fps;
  // The narrator lists the remaining evidence stages in one sentence.
  // Keep them grouped rather than inventing per-word highlight timings.
  const allEvidenceAt = cueStart(cues, ["does not replace"], 6);
  const freshReviewAt = cueStart(cues, ["A later push needs a fresh review"], 25);
  const freshReview = seconds >= freshReviewAt;
  const allEvidence = seconds >= allEvidenceAt || freshReview;
  return (
    <>
      <div className="cine-chapter-heading">
        <span className="cine-kicker">
          A GREEN CHECK IS NOT THE WHOLE STORY
        </span>
        <h1>
          Different questions.
          <br />
          <em>Different evidence.</em>
        </h1>
      </div>
      <div className="cine-evidence">
        {types.map((e, i) => (
          <section key={e[0]} className={allEvidence || i === 0 ? "is-active" : ""}>
            <div className="cine-evidence-number">0{i + 1}</div>
            <span>{e[0]}</span>
            <h3>{e[1]}</h3>
            <p>{e[2]}</p>
          </section>
        ))}
      </div>
      <div className="cine-bottom-thesis">
        {freshReview
          ? "New revision. Fresh review. Evidence must match the change."
          : "Revision + configuration + workload + result. Every claim needs all four."}
      </div>
    </>
  );
};

const Closing: React.FC<{
  frame: number;
  fps: number;
  motion: boolean;
  demoClips: Clip[];
}> = ({ frame, fps, motion, demoClips }) => {
  const cues = useContext(Cues);
  const seconds = frame / fps;
  const projectsAt = cueStart(cues, ["These four projects"], 9);
  const questionAt = cueStart(cues, ["next question"], 35);
  const question = seconds >= questionAt;
  return (
    <>
      <div className="cine-closing-film">
        <Footage clip={demoClips[3] ?? demoClips[2]} frame={frame} fps={fps} />
      </div>
      <div className="cine-closing-shade" />
      <div className="cine-closing">
        <span className="cine-kicker">NAND2ANYTHING</span>
        <h1>
          {question ? "How far can" : "Build the system."}
          <br />
          <em>{question ? "this process scale?" : "Improve the factory."}</em>
        </h1>
        <p>
          AI-driven engineering makes complete
          <br />
          hardware systems more achievable.
        </p>
        {!question ? (
          <>
            <div className="cine-closing-projects">
              {projects.map((p, i) => (
                <div
                  key={p.name}
                  style={{
                    opacity: motion
                      ? reveal(frame, projectsAt * fps + i * 10)
                      : 1,
                  }}
                >
                  <span>0{i + 1}</span>
                  <strong>{p.isa}</strong>
                  <small>{p.name}</small>
                  <div className="cine-source-count">
                    {Math.round(
                      projectSize.projects[i].rtl_nonblank_lines *
                        (motion
                          ? reveal(frame, projectsAt * fps + i * 10, 36)
                          : 1),
                    ).toLocaleString("en-US")}
                  </div>
                  <div className="cine-source-bar">
                    <i
                      style={{
                        width: `${((100 * projectSize.projects[i].rtl_nonblank_lines) / projectSize.projects[3].rtl_nonblank_lines) * (motion ? reveal(frame, projectsAt * fps + i * 10, 36) : 1)}%`,
                      }}
                    />
                  </div>
                </div>
              ))}
            </div>
            <div
              className="cine-size-caption"
              style={{ opacity: motion ? reveal(frame, projectsAt * fps) : 1 }}
            >
              RTL nonblank lines · snapshot {projectSize.snapshot_date} /{" "}
              {projectSize.snapshot_commit.slice(0, 7)}
              <br />
              <span>
                Excludes third-party and shared code. Source size is not chip
                area, quality or a direct complexity measure.
              </span>
            </div>
          </>
        ) : (
          <div
            className="cine-closing-cta"
            style={{
              opacity: motion ? reveal(frame, questionAt * fps, 18) : 1,
            }}
          >
            <span>EXPLORE THE PROJECTS</span>
            <strong>amichai-bd.github.io/nand2anything/</strong>
            <div>github.com/amichai-bd/nand2anything</div>
            <small>Source repository · access may be required</small>
          </div>
        )}
        <div className="cine-closing-rule" />
        <div className="cine-closing-footnote">
          Demonstrated today: FPGA systems. ASIC work remains exploratory.
        </div>
      </div>
    </>
  );
};

export const CinematicScene: React.FC<SceneProps> = ({
  scene,
  motion,
  clips,
  demoClips = [],
  cues = [],
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  // Keep the actual first frame useful as an MP4 thumbnail and hold the
  // final takeaway instead of ending on an almost-black fade frame.
  const fade = motion
    ? Math.min(
        scene.number === 1 ? 1 : reveal(frame, 0, 18),
        scene.number === 11
          ? 1
          : clamp((scene.durationSeconds * fps - frame) / 12),
      )
    : 1;
  let content: React.ReactNode;
  if (scene.number === 1)
    content = <Opening {...{ frame, fps, motion, demoClips, scene }} />;
  else if (scene.number === 2)
    content = <Factory {...{ frame, fps, motion }} />;
  else if (scene.number >= 3 && scene.number <= 6)
    content = <Project {...{ scene, frame, fps, motion, demoClips }} />;
  else if (scene.number === 7)
    content = <Demo {...{ scene, frame, fps, clips }} />;
  else if (scene.number === 8)
    content = <Workflow {...{ frame, fps, motion, scene }} />;
  else if (scene.number === 9)
    content = <Performance {...{ frame, fps, motion, scene }} />;
  else if (scene.number === 10)
    content = <Evidence {...{ frame, fps, scene }} />;
  else content = <Closing {...{ frame, fps, motion, demoClips }} />;
  return (
    <Cues.Provider value={cues}>
      <AbsoluteFill className="cinematic">
        <Trace frame={frame} motion={motion} />
        <div className="cine-grain" />
        <div className="cine-scene" style={{ opacity: fade }}>
          {content}
        </div>
        <div className="cine-topline">
          <span>NAND2ANYTHING</span>
          <span>AN AI-DRIVEN ENGINEERING FACTORY</span>
          <span>{String(scene.number).padStart(2, "0")} / 11</span>
        </div>
        <div className="cine-timebar">
          <i
            style={{
              width: `${clamp(frame / (scene.durationSeconds * fps)) * 100}%`,
            }}
          />
        </div>
      </AbsoluteFill>
    </Cues.Provider>
  );
};
