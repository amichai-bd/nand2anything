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
  cueAt,
  cueStart,
  type NarrationCue,
  type SceneProps,
  type Scene,
  type Clip,
} from "../shared";
import performance from "../../data/performance.json";
import projectSize from "../../data/project-size.json";
import "./ChipFactoryScene.css";

const TEAL = "#087f80";
const clamp = (n: number) => Math.max(0, Math.min(1, n));
const enter = (frame: number, delay = 0, duration = 22) =>
  1 - Math.pow(1 - clamp((frame - delay) / duration), 3);
const projects = [
  {
    name: "nand2tetris",
    short: "Hack",
    tag: "The whole small stack",
    level: 1,
  },
  {
    name: "nand2mario",
    short: "Game Boy",
    tag: "Hardware compatibility",
    level: 2,
  },
  {
    name: "nand2doom",
    short: "RV32IM",
    tag: "Memory + real-time display",
    level: 3,
  },
  {
    name: "nand2linux",
    short: "RV32IMA",
    tag: "OS support + observability",
    level: 4,
  },
];
const stations = [
  ["Architecture", "Interfaces + intent"],
  ["RTL + hardware", "Implement the design"],
  ["Software", "Runtime + drivers"],
  ["DV + regression", "Check the behavior"],
  ["FPGA + build", "Map to real hardware"],
  ["DevOps + CI", "Repeatable integration"],
  ["Git + GitHub", "Trace every change"],
  ["QA + performance", "Measure the system"],
];

const SpeechContext = createContext<{ cues: NarrationCue[]; seconds: number }>({
  cues: [],
  seconds: 0,
});
const useSpeech = () => {
  const { cues, seconds } = useContext(SpeechContext);
  return {
    cues,
    seconds,
    cue: cueAt(cues, seconds),
    text: cueAt(cues, seconds)?.text.toLowerCase() ?? "",
    hasCues: cues.length > 0,
  };
};
const mentions = (text: string, words: string[]) =>
  words.some((word) => {
    const w = word.toLowerCase().trim();
    return w.length <= 3
      ? new RegExp(`(?:^|\\W)${w}(?:$|\\W)`).test(text)
      : text.includes(w);
  });
const stationWords = [
  ["architecture", "hardware"],
  ["rtl"],
  ["verification", " dv"],
  ["software", "firmware"],
  ["fpga"],
  ["ci", "devops"],
  ["build"],
  ["qa", "regression"],
];
const floorWords = [
  ["architecture", "interfaces"],
  ["rtl", "implement"],
  ["software", "firmware"],
  ["dv", "qa", "regression", "failing test"],
  ["fpga", "build"],
  ["devops", "ci"],
  ["git", "github", "traceable"],
  ["qa", "performance", "measurement"],
];
const groupWords = (title: string): string[] =>
  title.toLowerCase().includes("translation")
    ? ["tlb", "tlbs", "virtual memory", "translation", "sv32"]
    : title.toLowerCase().includes("cpu")
      ? [
          "processor",
          "cpu",
          "architecture",
          "csr", "csrs",
          "atomic",
          "machine",
          "supervisor",
        ]
      : title.toLowerCase().includes("cache") ||
          title.toLowerCase().includes("memory hierarchy")
        ? ["cache", "prediction", "prefetch", "memory hierarchy"]
        : title.toLowerCase().includes("memory,")
          ? ["sdram", "clock-domain", "dma"]
          : title.toLowerCase().includes("display") ||
              title.toLowerCase().includes("ppu")
            ? [
                "display",
                "screen",
                "vga",
                "framebuffer",
                "pixel",
                "ppu",
                "pmon",
                "counter",
              ]
            : title.toLowerCase().includes("software") ||
                title.toLowerCase().includes("runtime")
              ? [
                  "software",
                  "compiler",
                  "runtime",
                  "driver",
                  "opensbi",
                  "device tree",
                  "linux",
                  "jack",
                ]
              : ["application", "tetris", "game", "tool"];

const ChipIcon: React.FC<{ size?: number; active?: boolean }> = ({
  size = 64,
  active = false,
}) => (
  <svg width={size} height={size} viewBox="0 0 100 100" aria-hidden="true">
    <g fill="none" stroke="currentColor" strokeWidth="4">
      {[25, 42, 59, 76].map((v) => (
        <g key={v}>
          <path d={`M${v} 3v13 M${v} 84v13 M3 ${v}h13 M84 ${v}h13`} />
        </g>
      ))}
      <rect
        x="17"
        y="17"
        width="66"
        height="66"
        rx="10"
        fill={active ? TEAL : "#fff9ef"}
      />
      <rect
        x="32"
        y="32"
        width="36"
        height="36"
        rx="4"
        stroke={active ? "#fff9ef" : "currentColor"}
      />
    </g>
  </svg>
);
const AgentIcon: React.FC<{ index: number; active: boolean }> = ({
  index,
  active,
}) => (
  <div className={"cf-agent " + (active ? "active" : "")}>
    <svg width="50" height="40" viewBox="0 0 50 40">
      <path d="M25 2v7M20 2h10" stroke="currentColor" strokeWidth="3" />
      <rect
        x="7"
        y="10"
        width="36"
        height="26"
        rx="8"
        fill="none"
        stroke="currentColor"
        strokeWidth="3"
      />
      <circle cx="18" cy="22" r="3" fill="currentColor" />
      <circle cx="32" cy="22" r="3" fill="currentColor" />
      <path d="M19 30h12" stroke="currentColor" strokeWidth="2" />
    </svg>
    <span>AI {String(index + 1).padStart(2, "0")}</span>
  </div>
);
const Conveyor: React.FC<{
  frame: number;
  motion: boolean;
  className?: string;
}> = ({ frame, motion, className = "" }) => (
  <div className={"cf-conveyor " + className}>
    <div className="cf-belt-line" />
    {Array.from({ length: 24 }, (_, i) => (
      <i
        key={i}
        style={{ left: `${i * 4.5 - 4 + (motion ? (frame % 45) / 10 : 0)}%` }}
      />
    ))}
    <span className="cf-belt-label">ENGINEERING FLOW</span>
    {[0, 1, 2].map((i) => (
      <b
        key={i}
        style={{ left: `${(i * 33 + (motion ? frame * 0.09 : 12)) % 100}%` }}
      >
        <ChipIcon size={38} />
      </b>
    ))}
  </div>
);

const FactoryHero: React.FC<{
  frame: number;
  motion: boolean;
  closing?: boolean;
}> = ({ frame, motion, closing = false }) => {
  const t = motion ? frame : 999;
  const speech = useSpeech();
  const active = (i: number) =>
    speech.hasCues && mentions(speech.text, stationWords[i]);
  const stage = (words: string[], fallback = 0) =>
    closing || !speech.hasCues
      ? fallback
      : cueStart(speech.cues, words, fallback / 30) * 30;
  const factoryStart = stage(["nand2anything is"]);
  const agentsStart = stage(["hardware, rtl"]);
  const outputStart = stage(["goal is to coordinate"]);
  const projectsStart = stage(["four projects"]);
  const sizeStart=speech.hasCues?cueStart(speech.cues,["These four projects"],9.5)*30:0;
  const sizeProgress=motion?enter(frame,sizeStart,30):1;
  const sizeFor=(name:string)=>projectSize.projects.find(p=>p.project===name)!.rtl_nonblank_lines;
  const largestSize=Math.max(...projectSize.projects.map(p=>p.rtl_nonblank_lines));

  return (
    <div className="cf-hero">
      {speech.hasCues && !closing && (
        <div
          className="cf-opening-premise"
          style={{ opacity: 1 - enter(t, factoryStart, 16) }}
        >
          <span>THE PREMISE</span>
          <h2>
            AI can help build
            <br />
            complete hardware systems.
          </h2>
        </div>
      )}
      <div className="cf-hero-flow">
        <div
          className="cf-intent"
          style={{
            opacity: enter(t),
            transform: `translateX(${(1 - enter(t)) * -50}px)`,
          }}
        >
          <span className="cf-mini-label">INPUT / HUMAN</span>
          <div className="cf-intent-lines">
            <i />
            <i />
            <i />
          </div>
          <h2>Intent</h2>
          <p>
            Goals · interfaces
            <br />
            acceptance criteria
          </p>
        </div>
        <div
          className="cf-flow-arrow"
          style={{ opacity: enter(t, factoryStart) }}
        >
          →
        </div>
        <div
          className="cf-main-factory"
          style={{
            opacity: enter(t, factoryStart),
            transform: `translateY(${(1 - enter(t, factoryStart)) * 30}px)`,
          }}
        >
          <div className="cf-roof">
            <span>nand2anything</span>
            <div className="cf-lights">
              <i />
              <i />
              <i />
            </div>
          </div>
          <div className="cf-factory-body">
            <div className="cf-factory-word">AI ENGINEERING FACTORY</div>
            <div
              className="cf-factory-agents"
              style={{ opacity: enter(t, agentsStart) }}
            >
              {["HW", "RTL", "DV", "SW", "FPGA", "CI", "BUILD", "QA"].map(
                (s, i) => (
                  <div key={s} className={active(i) ? "is-active" : ""}>
                    <AgentIcon index={i} active={active(i)} />
                    <strong>{s}</strong>
                  </div>
                ),
              )}
            </div>
            <Conveyor frame={frame} motion={motion} />
          </div>
        </div>
        <div
          className="cf-flow-arrow"
          style={{ opacity: enter(t, outputStart) }}
        >
          →
        </div>
        <div
          className="cf-output"
          style={{
            opacity: enter(t, outputStart),
            transform: `translateX(${(1 - enter(t, outputStart)) * 50}px)`,
          }}
        >
          <span className="cf-mini-label">OUTPUT / WORKING</span>
          <ChipIcon size={100} active />
          <h2>System</h2>
          <p>
            Hardware + software
            <br />
            running on an FPGA
          </p>
        </div>
      </div>
      <div className="cf-feedback" style={{ opacity: enter(t, outputStart) }}>
        <span>↶</span>
        <b>Evidence returns to the factory</b>
        <i /> tests · builds · regressions · performance
      </div>
      <div className="cf-product-row">
        {projects.map((p, i) => (
          <div
            className="cf-product"
            key={p.name}
            style={{
              opacity: enter(t, projectsStart + i * 3),
              transform: `translateY(${(1 - enter(t, projectsStart + i * 3)) * 20}px)`,
            }}
          >
            <ChipIcon size={45} />
            <div>
              <span>0{i + 1}</span>
              <h3>{p.name}</h3>
              <p>{p.short}</p>
            </div>
            {closing ? <div className="cf-rtl-size" style={{opacity:sizeProgress}}><strong>{(sizeFor(p.name)/1000).toFixed(1)}k</strong><div><i style={{width:`${100*sizeFor(p.name)/largestSize*sizeProgress}%`}}/></div></div> : <div className="cf-complexity">
              {[1, 2, 3, 4].map((j) => (
                <i key={j} className={j <= p.level ? "lit" : ""} />
              ))}
            </div>}
          </div>
        ))}
      </div>
      {closing&&<div className="cf-source-size-note" style={{opacity:sizeProgress}}><strong>RTL nonblank lines · snapshot {projectSize.snapshot_date} / {projectSize.snapshot_commit.slice(0,7)}</strong><span>Excludes third-party and shared common code. Source size is not chip area, quality or a direct complexity measure.</span></div>}
      <div className="cf-hero-note">
        {closing
          ? "From a small complete stack to a Linux-capable platform. The engineering method grows with the system."
          : "An engineering factory, not a silicon fabrication claim. Every demonstration runs on an FPGA."}
      </div>
      {closing && <div className="cf-closing-cta" style={{opacity:motion?enter(frame,cueStart(speech.cues,["next question"],36)*30,18):1}}><strong>Explore the factory <span>→</span> amichai-bd.github.io/nand2anything/</strong><small>Source: github.com/amichai-bd/nand2anything · private repository; access required</small></div>}
    </div>
  );
};

const FactoryFloor: React.FC<{ frame: number; motion: boolean }> = ({
  frame,
  motion,
}) => {
  const t = motion ? frame : 999;
  const speech = useSpeech();
  const active = (i: number) =>
    speech.hasCues && mentions(speech.text, floorWords[i]);
  return (
    <div className="cf-floor">
      <div className="cf-floor-heading">
        <span className="cf-pill">ONE SHARED PROJECT</span>
        <h2>Specialized workstreams. Connected feedback.</h2>
      </div>
      <div className="cf-stations">
        {stations.map(([label, sub], i) => (
          <div
            className={"cf-station " + (active(i) ? "active" : "")}
            key={label}
            style={{
              opacity: enter(t, i * 8),
              transform: `translateY(${(1 - enter(t, i * 8)) * 25}px)`,
            }}
          >
            <div className="cf-station-top">
              <AgentIcon index={i} active={active(i)} />
              <span>STATION {String(i + 1).padStart(2, "0")}</span>
            </div>
            <h3>{label}</h3>
            <p>{sub}</p>
            <div className="cf-station-status">
              <i /> {active(i) ? "ACTIVE WORKSTREAM" : "CONNECTED WORKSTREAM"}
            </div>
          </div>
        ))}
      </div>
      <Conveyor frame={frame} motion={motion} />
      <div className="cf-floor-feedback">
        <b>↻</b>
        <span>A failing test can change implementation.</span>
        <span>A performance result can change architecture.</span>
      </div>
    </div>
  );
};

const ProjectFloor: React.FC<{
  scene: Scene;
  frame: number;
  motion: boolean;
}> = ({ scene, frame, motion }) => {
  const speech = useSpeech();
  const p = projects[scene.number - 3];
  const pages = scene.featureGroups.length > 4 ? 2 : 1;
  const span = (scene.durationSeconds * 30) / pages;
  const page =
    pages === 1
      ? 0
      : speech.hasCues
        ? speech.seconds >=
          cueStart(
            speech.cues,
            ["system also includes", "sdram clock-domain"],
            scene.durationSeconds / 2,
          )
          ? 1
          : 0
        : Math.min(pages - 1, Math.floor(frame / span));
  const groups =
    pages > 1
      ? scene.featureGroups.slice(page * 3, page * 3 + 3)
      : scene.featureGroups;
  const local =
    speech.hasCues && pages > 1
      ? frame -
        (page === 1
          ? cueStart(
              speech.cues,
              ["system also includes", "sdram clock-domain"],
              scene.durationSeconds / 2,
            ) * 30
          : 0)
      : frame % span;
  return (
    <div className="cf-project-floor">
      <div className="cf-project-banner">
        <div className="cf-project-emblem">
          <ChipIcon size={72} active />
          <div>
            <span>PRODUCTION LINE / 0{p.level}</span>
            <h2>{p.short}</h2>
          </div>
        </div>
        <div className="cf-project-tag">
          {p.tag}
          <div className="cf-small-chain">
            {["Architecture", "RTL + SW", "Verification", "FPGA"].map(
              (x, i) => (
                <React.Fragment key={x}>
                  <b
                    className={
                      speech.hasCues &&
                      mentions(
                        speech.text,
                        [
                          ["architecture"],
                          ["rtl", "software"],
                          ["verification"],
                          ["fpga"],
                        ][i],
                      )
                        ? "active"
                        : ""
                    }
                  >
                    {x}
                  </b>
                  {i < 3 && <span>→</span>}
                </React.Fragment>
              ),
            )}
          </div>
        </div>
        <div className="cf-level">
          <span>SYSTEM SCOPE</span>
          {[1, 2, 3, 4].map((j) => (
            <i key={j} className={j <= p.level ? "lit" : ""} />
          ))}
        </div>
      </div>
      <div
        className={
          "cf-feature-floor " + (groups.length === 3 ? "three" : "four")
        }
      >
        {groups.map((g, i) => {
          const e = motion ? enter(local, 8 * i) : 1;
          const speaking =
            speech.hasCues && mentions(speech.text, groupWords(g.title));
          const focus =
            speaking && speech.cue
              ? Math.min(
                  enter((speech.seconds - speech.cue.startSeconds) * 30, 0, 9),
                  clamp((speech.cue.endSeconds - speech.seconds) / 0.2),
                )
              : 0;
          return (
            <section
              key={g.title}
              style={{
                opacity: e,
                transform: `translateY(${(1 - e) * 24}px) scale(${1 + (motion ? 0.018 : 0) * focus})`,
                position: "relative",
                zIndex: speaking ? 2 : 1,
                borderColor: speaking ? "#087f80" : "#b3c3ba",
                boxShadow: speaking
                  ? `0 0 0 2px #087f80, 0 ${8 * focus}px ${18 * focus}px #162c3d18`
                  : undefined,
              }}
            >
              <header>
                <span>{String(page * 3 + i + 1).padStart(2, "0")}</span>
                <h3>{g.title}</h3>
                <i
                  className={
                    speech.hasCues && mentions(speech.text, groupWords(g.title))
                      ? "active"
                      : ""
                  }
                />
              </header>
              <ul>
                {g.features.map((f) => (
                  <li key={f}>{f}</li>
                ))}
              </ul>
            </section>
          );
        })}
      </div>
      <div className="cf-project-bottom">
        <span>
          {pages > 1
            ? `FEATURE INVENTORY ${page + 1} / ${pages}`
            : "HARDWARE + SOFTWARE + INTEGRATION"}
        </span>
        <p>
          {scene.number === 4
            ? "Existing games; custom compatible system. This version has no audio output."
            : scene.number === 5
              ? "Upstream Doom engine. Custom processor, platform integration and display path."
              : scene.number === 6
                ? "Upstream Linux and OpenSBI. Custom platform, boot integration, drivers and observability."
                : "Hack architecture. A complete path from Jack source to VGA pixels."}
        </p>
      </div>
    </div>
  );
};

const DemoFloor: React.FC<{
  clips: Clip[];
  frame: number;
  motion: boolean;
}> = ({ clips, frame, motion }) => (
  <div className="cf-demo-floor">
    <div className="cf-demo-aside">
      <span className="cf-pill">FACTORY OUTPUT</span>
      <h2>
        Not just
        <br />a simulation.
      </h2>
      <p>
        Programs running
        <br />
        on the FPGA.
      </p>
      <div className="cf-demo-check">
        <i /> Hardware
      </div>
      <div className="cf-demo-check">
        <i /> Software
      </div>
      <div className="cf-demo-check">
        <i /> Real VGA output
      </div>
      <ChipIcon size={110} active />
      <small>
        Owner-recorded footage
        <br />
        DE2-115 platform
      </small>
    </div>
    <div className="cf-monitor">
      <div className="cf-monitor-top">
        <i />
        <i />
        <i />
        <span>RECORDED FPGA DEMONSTRATION</span>
      </div>
      <div className="cf-screen">
        <div className="cf-media-placeholder">
          <ChipIcon size={100} />
          <h2>FPGA footage</h2>
          <p>Mario · Freedoom · Linux</p>
        </div>
        {clips.map((c, i) => (
          <Sequence
            key={i}
            from={Math.round(c.offsetSeconds * 30)}
            durationInFrames={Math.round(c.durationSeconds * 30)}
          >
            <OffthreadVideo
              muted
              src={localAsset(c.src)}
              trimBefore={Math.round(c.trimBeforeSeconds * 30)}
              style={{
                width: "100%",
                height: "100%",
                objectFit: "contain",
                background: "#101b24",
              }}
            />
            <div className="cf-video-label">{c.label}</div>
          </Sequence>
        ))}
      </div>
      <div className="cf-monitor-foot">
        <span>● VGA SIGNAL</span>
        <span>Hardware proof, not a benchmark FPS claim</span>
      </div>
    </div>
    <Conveyor frame={frame} motion={motion} />
  </div>
);

const Workflow: React.FC<{ frame: number; motion: boolean }> = ({
  frame,
  motion,
}) => {
  const speech = useSpeech();
  const steps = [
    ["Epic + issue", "Bound the work"],
    ["Branch + worktree", "Isolate each writer"],
    ["Implement + test", "Author records evidence"],
    ["Draft PR", "Link code and results"],
    ["Independent review", "Audit the recorded evidence"],
    ["CI gate + merge", "Verify integration"],
  ];
  const workflowWords = [
    ["epic", "issues define"],
    ["branch", "worktree", "working directories"],
    ["author updates", "runs the tests", "fixes failures"],
    ["pull request with evidence"],
    ["reviewer", "fresh review"],
    ["change can merge", "checks are green"],
  ];
  const active = (i: number) =>
    speech.hasCues && mentions(speech.text, workflowWords[i]);
  return (
    <div className="cf-workflow">
      <div className="cf-workflow-statement">
        <span className="cf-pill">AUTONOMOUS COORDINATION</span>
        <h2>Intent becomes a traceable change.</h2>
      </div>
      <div className="cf-workflow-path">
        {steps.map(([title, sub], i) => (
          <div
            key={title}
            className={"cf-work-step " + (active(i) ? "active" : "")}
            style={{ opacity: motion ? enter(frame, i * 12) : 1 }}
          >
            <span className="cf-step-number">{i + 1}</span>
            <h3>{title}</h3>
            <p>{sub}</p>
            <div className="cf-step-visual">
              {i === 1 ? (
                <>
                  <i />
                  <i />
                  <i />
                </>
              ) : i === 2 ? (
                <span>
                  RTL + SW
                  <br />
                  TEST + FIX
                </span>
              ) : i === 3 ? (
                <span>
                  DIFF
                  <br />+ EVIDENCE
                </span>
              ) : i === 4 ? (
                <span>
                  READ
                  <br />
                  REVIEW
                </span>
              ) : i === 5 ? (
                <span>
                  GREEN
                  <br />
                  INTEGRATE
                </span>
              ) : (
                <span>
                  GOAL
                  <br />
                  SCOPE
                </span>
              )}
            </div>
          </div>
        ))}
      </div>
      <div className="cf-workflow-bottom">
        <div>
          <AgentIcon index={0} active />
          <strong>AI orchestrator</strong>
          <p>Plans, coordinates and advances bounded work.</p>
        </div>
        <div className="cf-owner">
          <strong>Human owner</strong>
          <p>Sets intent, priorities and acceptance criteria.</p>
        </div>
      </div>
      <div className="cf-feedback">
        <span>↶</span>
        <b>Failures and findings return to implementation.</b>
        <i /> No evidence, no completion claim.
      </div>
    </div>
  );
};

const PerformanceFloor: React.FC<{
  frame: number;
  motion: boolean;
  durationSeconds: number;
}> = ({ frame, motion, durationSeconds }) => {
  const speech = useSpeech();
  const pageFrames = (durationSeconds * 30) / 4;
  const cacheStart = cueStart(speech.cues, ["cache geometry"], 0),
    tlbStart = cueStart(speech.cues, ["tlb capacity"], durationSeconds * 0.28),
    memoryStart = cueStart(
      speech.cues,
      ["prefetch and instruction"],
      durationSeconds * 0.42,
    ),
    boardStart = cueStart(
      speech.cues,
      ["simulation slice fps"],
      durationSeconds * 0.72,
    ),
    loopStart = cueStart(
      speech.cues,
      ["pmon and performance"],
      durationSeconds * 0.87,
    );
  const page = speech.hasCues
    ? speech.seconds < cacheStart
      ? -1
      : speech.seconds < tlbStart
        ? 0
        : speech.seconds < memoryStart
          ? 1
          : speech.seconds < boardStart
            ? 2
            : speech.seconds < loopStart
              ? 3
              : 4
    : Math.min(3, Math.floor(frame / pageFrames));
  const cardIds =
    page === 0 ? [266, 311] : page === 1 ? [340] : [384, 360, 367];
  const cards = cardIds.map(
    (id) => performance.milestones.find((m) => m.pr === id)!,
  );
  const local = speech.hasCues
    ? frame -
      30 *
        (page === 0
          ? cacheStart
          : page === 1
            ? tlbStart
            : page === 2
              ? memoryStart
              : boardStart)
    : frame % pageFrames;
  return (
    <div className="cf-performance">
      <div className="cf-measure-loop">
        {["MEASURE", "FORM A HYPOTHESIS", "CHANGE + VERIFY", "REMEASURE"].map(
          (s, i) => (
            <React.Fragment key={s}>
              <span
                className={
                  speech.hasCues &&
                  mentions(
                    speech.text,
                    [
                      ["measure", "counter"],
                      ["bottleneck"],
                      ["implement", "correctness"],
                      ["measure again"],
                    ][i],
                  )
                    ? "active"
                    : ""
                }
              >
                {s}
              </span>
              {i < 3 && <b>→</b>}
            </React.Fragment>
          ),
        )}
      </div>
      {page === -1 || page === 4 ? (
        <div className="cf-metric-dashboard">
          <h2>
            {page === 4
              ? "Counters close the feedback loop."
              : "Performance is not a single number."}
          </h2>
          <div>
            {[
              ["IPC", "Useful work per cycle"],
              ["CLOCK", "Cycles per second"],
              ["SIMULATION", "Controlled workload and revision"],
              ["BOARD FPS", "A real application on hardware"],
            ].map(([a, b]) => (
              <section key={a}>
                <ChipIcon size={65} />
                <h3>{a}</h3>
                <p>{b}</p>
              </section>
            ))}
          </div>
          <p>
            Identify the bottleneck → implement a change → check correctness →
            measure again
          </p>
        </div>
      ) : page < 3 ? (
        <div
          className={
            "cf-perf-pair " +
            (cards.length === 3 ? "triple" : cards.length === 1 ? "single" : "")
          }
        >
          {cards.map((m) => {
            const v =
              m.matched_boot_simulation.find((b) => b.tier === "standard") ??
              m.matched_boot_simulation[0];
            const r = motion ? enter(local, 0, 22) : 1;
            const max = Math.max(v.before, v.after) * 1.18;
            return (
              <section key={m.pr} style={{borderColor: mentions(speech.text, m.pr===266?["cache"]:m.pr===311?["branch"]:m.pr===340?["tlb"]:m.pr===384?["prefetch","instruction supply"]:["sdram","clock"]) ? "#087f80" : "#aec2b6"}}>
                <span className="cf-mini-label">
                  STATION UPGRADE / PR #{m.pr}
                </span>
                <h2>{m.title}</h2>
                <div className="cf-gain">
                  +{v.reported_relative_percent}%
                  <small>weighted Linux boot-phase IPC</small>
                </div>
                <div className="cf-bars">
                  <div>
                    <b>Before</b>
                    <em>
                      <i style={{ width: `${(v.before / max) * 100 * r}%` }} />
                    </em>
                    <strong>{v.before.toFixed(4)}</strong>
                  </div>
                  <div className="after">
                    <b>After</b>
                    <em>
                      <i style={{ width: `${(v.after / max) * 100 * r}%` }} />
                    </em>
                    <strong>{v.after.toFixed(4)}</strong>
                  </div>
                </div>
                {m.pr === 266 && <p className="cf-tradeoff">Frozen microbenchmarks unchanged; slight D-fill latency tradeoff.</p>}
                <div className="cf-perf-meta">
                  {v.tier.toUpperCase()} SIMULATION · MATCHED PAIR
                  <br />
                  {v.before_commit.slice(0, 7)} → {v.after_commit.slice(0, 7)}
                </div>
              </section>
            );
          })}
        </div>
      ) : (
        <div className="cf-perf-pair">
          {[
            performance.physical_donut_observations[0],
            performance.physical_donut_observations[
              performance.physical_donut_observations.length - 1
            ],
          ].map((o) => (
            <section key={o.pr}>
              <span className="cf-mini-label">PHYSICAL BOARD / PR #{o.pr}</span>
              <h2>Linux ASCII donut</h2>
              <div className="cf-gain">
                {o.value}
                <small>full-frame FPS</small>
              </div>
              <div className="cf-board-stamp">
                <ChipIcon size={80} />
                <div>
                  DE2-115
                  <br />
                  CPU {o.cpu_mhz} MHz
                  <br />
                  {o.date}
                </div>
              </div>
              <div className="cf-perf-meta">
                SEPARATE HISTORICAL OBSERVATION
                <br />
                {o.programmed_source_commit.slice(0, 7)}
              </div>
            </section>
          ))}
        </div>
      )}
      <div className="cf-performance-caveat">
        <b>
          {page === 3
            ? "Separate historical board observations, not a controlled before/after gain."
            : "Different upgrades. Different baselines. Never add the percentages."}
        </b>
        <span>
          IPC ≠ clock frequency ≠ simulated slice FPS ≠ physical full-frame FPS
        </span>
      </div>
    </div>
  );
};

const EvidenceFloor: React.FC<{ frame: number; motion: boolean }> = ({
  frame,
  motion,
}) => {
  const speech=useSpeech();
  const rows = [
    ["FAST CI", "Integration discipline", "Fast Python and static checks"],
    [
      "RTL SIMULATION",
      "Behavior and architecture",
      "Workloads, assertions and regression",
    ],
    ["FPGA BUILD", "Implementation feasibility", "Synthesis, fit and timing"],
    [
      "PHYSICAL BOARD",
      "The integrated system",
      "Programmed hardware and recorded output",
    ],
  ];
  return (
    <div className="cf-evidence">
      <div className="cf-evidence-lead">
        <h2>
          Every station answers
          <br />a different question.
        </h2>
        <p>
          Keep the evidence attached
          <br />
          to its revision and configuration.
        </p>
        <div className="cf-evidence-seal">
          <ChipIcon size={100} />
          <span>
            TRACEABLE
            <br />
            ENGINEERING
          </span>
        </div>
      </div>
      <div className="cf-evidence-rows">
        {rows.map(([title, question, detail], i) => (
          <div
            key={title}
            style={{
              opacity: motion ? enter(frame, i * 16) : 1,
              borderColor: mentions(speech.text, [["ci","static"],["rtl","simulation"],["quartus","fpga"],["board","physical"]][i]) ? "#087f80" : "#aec2b6",
              transform: `translateX(${motion ? (1 - enter(frame, i * 16)) * 40 : 0}px)`,
            }}
          >
            <span>{i + 1}</span>
            <div>
              <b>{title}</b>
              <h3>{question}</h3>
              <p>{detail}</p>
            </div>
            <i>✓</i>
          </div>
        ))}
      </div>
      <div className="cf-evidence-note">
        A green check in one lane is not proof for every other lane.
      </div>
    </div>
  );
};

export const ChipFactoryScene: React.FC<SceneProps> = ({
  scene,
  motion,
  clips,
  cues = [],
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const opacity = motion && scene.number !== 1
    ? interpolate(frame, [0, 12], [0, 1], { extrapolateRight: "clamp" })
    : 1;
  let content: React.ReactNode;
  if (scene.number === 1 || scene.number === 11)
    content = (
      <FactoryHero
        frame={frame}
        motion={motion}
        closing={scene.number === 11}
      />
    );
  else if (scene.number === 2)
    content = <FactoryFloor frame={frame} motion={motion} />;
  else if (scene.number >= 3 && scene.number <= 6)
    content = <ProjectFloor scene={scene} frame={frame} motion={motion} />;
  else if (scene.number === 7)
    content = <DemoFloor clips={clips} frame={frame} motion={motion} />;
  else if (scene.number === 8)
    content = <Workflow frame={frame} motion={motion} />;
  else if (scene.number === 9)
    content = (
      <PerformanceFloor
        frame={frame}
        motion={motion}
        durationSeconds={scene.durationSeconds}
      />
    );
  else content = <EvidenceFloor frame={frame} motion={motion} />;
  return (
    <SpeechContext.Provider value={{ cues, seconds: frame / fps }}>
      <AbsoluteFill className="chip-factory">
        <div className="cf-paper-grid" />
        <div className="cf-shell" style={{ opacity }}>
          <header className="cf-header">
            <div>
              <span className="cf-brand-dot" />
              NAND2ANYTHING <span className="cf-header-divider">/</span> THE
              CHIP FACTORY
            </div>
            <span className="cf-scene-count">
              {String(scene.number).padStart(2, "0")} — 11
            </span>
          </header>
          <h1 className="cf-title">
            {scene.number === 11
              ? "Intent in. Working systems out."
              : scene.title}
          </h1>
          <main className="cf-content">{content}</main>
          <footer className="cf-footer">
            <span>AI ENGINEERING · HARDWARE + SOFTWARE</span>
            <div className="cf-footer-projects">
              {projects.map((p, i) => (
                <b
                  key={p.name}
                  className={scene.number === i + 3 ? "active" : ""}
                >
                  {p.short}
                </b>
              ))}
            </div>
            <span>{scene.timing}</span>
          </footer>
        </div>
        <div
          className="cf-progress"
          style={{
            width: `${100 * clamp(frame / (scene.durationSeconds * fps))}%`,
          }}
        />
      </AbsoluteFill>
    </SpeechContext.Provider>
  );
};
