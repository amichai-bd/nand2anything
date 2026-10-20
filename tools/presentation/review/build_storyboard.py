#!/usr/bin/env python3
"""Build a dependency-free HTML story/structure review artifact. No media rendering."""
from pathlib import Path
import json
import html
import re
import shutil

HERE=Path(__file__).resolve().parent
CONTENT=HERE.parent/'data'/'story.json'
data=json.loads(CONTENT.read_text())
e=lambda value: html.escape(str(value),quote=True)

PROJECTS={
  3:{'name':'nand2tetris','subtitle':'The whole small stack','code':'HACK / JACK','scope':'Original Tetris in Jack. A small, visible end-to-end system.','nodes':[('Jack source','Original Tetris + minimal OS'),('Compiler → VM → assembler','Custom language and build tools'),('Hack CPU + memory','16-bit ISA · instruction ROM · RAM'),('Screen memory → VGA','512 × 256 monochrome image')],'annotation':'Display, frame pacing, debug and input interfaces connect the software stack to the FPGA.','diagram':'Source language → visible pixels'},
  4:{'name':'nand2mario','subtitle':'The compatibility problem','code':'LR35902 / DMG','scope':'Existing games. No audio output. Public-use game footage needs rights review.','nodes':[('Cartridge software','Existing games / licensed homebrew'),('LR35902-compatible CPU','Memory map · MBC1 · interrupts'),('PPU + DMA + timers','Background · window · sprites'),('Triple buffer → VGA','160 × 144 × 2-bit · 3× scanout')],'annotation':'A custom display path around Game Boy-compatible behavior. CPU/source lineage includes authorized adaptation.','diagram':'Compatibility across the system'},
  5:{'name':'nand2doom','subtitle':'A cached RISC-V platform','code':'RV32IM / BARE METAL','scope':'Custom platform + DoomGeneric port. Upstream engine and Freedoom assets.','nodes':[('DoomGeneric + runtime','Startup · linker · platform hooks'),('Six-stage RV32IM','Single issue · in order · machine mode'),('I-cache / D-cache ↔ SDRAM','Prediction · prefetch · arbitration'),('Pixel + palette buffers → VGA','DE2-115 · vblank swaps')],'annotation':'No MMU, no supervisor/user modes and no Linux are claimed for this bare-metal platform.','diagram':'Memory, compute and display'},
  6:{'name':'nand2linux','subtitle':'OS support. Bottlenecks made visible.','code':'RV32IMA / LINUX','scope':'Platform and integration work, not authorship of Linux. FPGA shell demonstrated.','nodes':[('OpenSBI → Linux → shell','Boot firmware · device tree · drivers'),('RV32IMA / M · S · U','CSRs · traps · atomics · Sv32'),('16-entry I-TLB / D-TLB','Separate translation paths'),('I/D caches ↔ SDRAM','Clock-domain crossing · boot-only DMA'),('Text VGA + peripherals','80 × 30 · UART · interrupts')],'annotation':'PMON + counters expose bottlenecks. Input shown in recorded Linux typing is JTAG-injected; physical PS/2-to-VT remains unproven.','diagram':'Privileged CPU → operating system'}
}

def footer(label,number):
    return f'<div class="frame-footer"><span>nand2anything / {e(label)}</span><span>{number:02d} / 11</span></div>'

def heading(eyebrow,title,lede=''):
    return f'<div class="eyebrow">{e(eyebrow)}</div><h2>{title}</h2>'+ (f'<p class="lede">{e(lede)}</p>' if lede else '')

def hero():
    return '''<div class="hero-layout"><div><div class="eyebrow">AI × hardware engineering</div><h2>nand2anything<span class="accent">.</span></h2><p class="hero-title">An AI-driven hardware<br>engineering factory.</p><p class="hero-sub">Not just code generation. A coordinated operation that turns intent into working FPGA systems.</p><div class="four-projects"><span>nand2tetris</span><span>nand2mario</span><span>nand2doom</span><span>nand2linux</span></div></div><div class="hero-diagram" role="img" aria-label="Static conceptual factory diagram: hardware and RTL, software and firmware, verification and QA, FPGA builds and DevOps are connected by shared project state and evidence."><div class="hero-node"><div class="micro">01 / Implement</div><strong>HW + RTL</strong><small>Architecture · interfaces</small></div><div class="hero-node"><div class="micro">02 / Integrate</div><strong>SW + firmware</strong><small>Toolchains · boot · drivers</small></div><div class="hero-node"><div class="micro">03 / Verify</div><strong>DV + QA</strong><small>Simulation · regression</small></div><div class="hero-node"><div class="micro">04 / Deliver</div><strong>FPGA + DevOps</strong><small>Builds · GitHub · CI</small></div><div class="diagram-caption">Shared project state. Evidence. Feedback.</div></div></div>'''+footer('The engineering operation',1)

def factory():
    streams=[('Architecture','Interfaces & intent','Requirements, system boundaries and acceptance criteria.'),('Implementation','HW · RTL · software','Hardware, software and firmware evolve together.'),('Verification','DV · QA · regression','Tests expose failures and protect existing behavior.'),('Physical implementation','FPGA & build flows','Synthesis, fit, timing and physical-board integration.'),('Infrastructure','DevOps & tooling','Reproducible builds, environments and host tools.'),('Improvement','Measurement & analysis','Find bottlenecks, form a hypothesis, check the result.')]
    body=heading('The thesis','One factory. <span class="accent">Connected workstreams.</span>','The work is broader than design → verification. Implementation, tools, validation and performance feed back into each other.')
    body+='<div class="factory-map">'
    for tag,title,desc in streams: body+=f'<div class="workstream"><div class="micro">{e(tag)}</div><h3>{e(title)}</h3><p>{e(desc)}</p></div>'
    body+='<div class="coordination"><strong>↔ Git / GitHub / CI ↔</strong><span>Shared state · bounded work · traceable changes · recorded evidence</span></div><div class="feedback"><span><b>↺</b> Failures return to implementation.</span><span><b>↺</b> Measurements return to architecture.</span></div></div>'
    return body+footer('Conceptual workstream map',2)

def project(scene):
    number=scene['number'];p=PROJECTS[number]
    body=f'<div class="project-head"><div><div class="eyebrow">Working system {number-2:02d} / 04</div><h2>{e(p["name"])}</h2><p class="lede">{e(p["subtitle"])}</p></div><div class="project-code">{e(p["code"])}</div></div>'
    body+='<div class="project-content"><div><div class="feature-inventory">'
    for group in scene['featureGroups']:
        body+=f'<div class="feature-row"><h3 class="group-label">{e(group["title"])}</h3><p class="feature-items">'+''.join(f'<span>{e(feature)}</span>' for feature in group['features'])+'</p></div>'
    body+='</div><p class="inventory-guide">FEATURE INVENTORY / SCAN ON SCREEN, NOT READ WORD FOR WORD</p></div>'
    body+=f'<div class="stack-schematic"><div class="placeholder-label">Architecture placeholder</div><h3>{e(p["diagram"])}</h3>'
    for index,(label,desc) in enumerate(p['nodes']):
        if index:body+='<div class="schematic-arrow" aria-hidden="true">↕</div>'
        body+=f'<div class="schematic-node {"core" if index==1 else ""}">{e(label)}<small>{e(desc)}</small></div>'
    body+=f'<p class="schematic-annotation">{e(p["annotation"])}</p></div></div><p class="scope-line"><b>Scope & lineage</b><span>{e(p["scope"])}</span></p>'
    return body+footer('Feature inventory + planned architecture graphic',number)

def demo(scene):
    body=heading('Physical-board evidence','From architecture <span class="accent">to the board.</span>','Proposed 55-second montage. The spoken introduction sits inside this slot as voiceover. No footage is edited or embedded here.')
    body+='<div class="demo-grid">'
    icons=['GB','RV','>_'];names=['Mario / Game Boy','Freedoom','Linux shell'];visuals=['Real FPGA / VGA game footage.','Real FPGA / VGA footage; source also shows the DE2-115 board and menu.','Linux terminal + ASCII donut.']
    for index,clip in enumerate(scene['demoClips']):
        source=f'{clip["sourceDurationSeconds"]:.1f}'
        segment=e(clip['proposedIn'])+('–'+e(clip['proposedOut']) if clip['proposedOut'] else '')
        body+=f'<div class="demo-card"><div class="demo-screen"><div class="clip-icon" aria-hidden="true">{e(icons[index])}</div><strong>{e(names[index])}</strong><span>Footage placeholder / uncut</span></div><div class="clip-details"><p>{e(visuals[index])}</p><p><b>Proposed source range</b><br>{segment}</p><div class="clip-time"><span>Source {source} s</span><strong>{clip["durationSeconds"]} s planned</strong></div></div></div>'
    body+='</div><div class="demo-boundaries"><p><strong>Media boundary.</strong> Commercial Mario footage needs public-release rights review. Use cleared footage for any later public version.</p><p><strong>Evidence boundary.</strong> Sources visually inspected; Hebrew audio not transcribed. Capture frame rate is not workload FPS.</p></div>'
    return body+footer('Placeholder-only montage plan / 55 seconds',7)

def workflow(scene):
    body=heading('Autonomous execution, bounded by intent','GitHub is the <span class="accent">coordination layer.</span>','Bounded scope. Acceptance criteria. Recorded evidence. Parallel work with isolated branches and worktrees.')
    body+='<div class="workflow"><div class="workflow-stages">'
    stages=[('Epic','Organize intent'),('Issue','Scope + acceptance'),('Worktree','Branch + implement'),('Pull request','Code + evidence'),('Review','Exact revision'),('Merge','Checks + regression')]
    for index,(title,desc) in enumerate(stages):body+=f'<div class="workflow-step {"gate" if index in [4,5] else ""}"><b>{index+1:02d}</b><strong>{e(title)}</strong><small>{e(desc)}</small></div>'
    body+='</div><div class="workflow-roles"><div class="role"><h3>Firstmate / orchestrate</h3><p>Select and claim work. Order dependencies. Coordinate parallel, isolated implementation.</p></div><div class="role"><h3>Author / implement + test</h3><p>Update code and specification. Run tests, fix failures and attach final scoped evidence.</p></div><div class="role"><h3>Reviewer / audit + gate</h3><p>Review the exact revision and evidence. Current policy: the reviewer does not rerun tests.</p></div></div><div class="review-loop"><span><b>↺ Findings → fixes → fresh review</b></span><span>New commits do not inherit an old approval.</span></div></div><p class="screen-note">Routine, in-scope issue-to-merge work has no human checkpoint. <strong>The owner sets direction and acceptance intent; out-of-scope decisions escalate.</strong></p>'
    return body+footer('Current workflow / historical examples may differ',8)

def performance():
    evidence=json.loads((HERE.parent/'data'/'performance.json').read_text())
    body=heading('Many bottlenecks. Separate measurements.','Performance grows<br><span class="accent">across the system.</span>','Cache, branch prediction, translation, SDRAM and instruction supply. No single cumulative speedup.')
    body+='<div class="performance-grid">'
    for item in evidence['milestones']:
        pairs=item['matched_boot_simulation']
        if not pairs: continue
        metric=next((p for p in pairs if p['tier']=='standard'),pairs[0])
        body+=f'<div class="performance-card"><div class="micro">PR #{item["pr"]} / {e(metric["tier"].upper())} SIMULATION</div><h3>{e(item["title"])}</h3><strong>{metric["before"]:.4f} → {metric["after"]:.4f}</strong><p>Weighted Linux boot-phase IPC<br>{metric["reported_relative_percent"]:+g}% · historical matched pair</p><small>{e(metric["before_commit"][:7])} → {e(metric["after_commit"][:7])}</small></div>'
    body+='</div><p class="screen-note"><strong>Do not add these gains.</strong> Each pair has its own baseline. Simulation slice FPS, board full-frame FPS and operating clocks are distinct tracks in the evidence ledger.</p>'
    return body+footer('Measure → hypothesis → change → correctness → remeasure',9)

def evidence():
    body=heading('Quality is infrastructure','Evidence is <span class="accent">part of the factory.</span>','Different checks answer different questions. None stands in for all the others.')
    cards=[('01 / Fast feedback','CI gate','Fast Python and static checks. A necessary integration gate, not an RTL or board sign-off.'),('02 / Behavioral evidence','RTL simulation','Design behavior, failure reproduction, correctness and regression against a defined setup.'),('03 / Implementability','FPGA implementation','Quartus build, fit and timing evidence for a particular device, revision and configuration.'),('04 / System integration','Physical-board evidence','The FPGA, peripherals and software working together on actual hardware.')]
    body+='<div class="evidence-grid">'
    for tag,title,desc in cards:body+=f'<div class="evidence-card"><div class="micro">{e(tag)}</div><h3>{e(title)}</h3><p>{e(desc)}</p></div>'
    body+='</div><div class="evidence-rule">CLAIM = revision + configuration + workload + measurement</div><p class="screen-note">A later push needs a fresh review of that revision. A completed task is not automatically a verified improvement.</p>'
    return body+footer('Distinct evidence roles / traceable claims',10)

def closing():
    body=heading('The takeaway','AI-driven engineering.<br><span class="accent">Across the whole system.</span>')
    body+='<p class="closing-line"><strong>Four working FPGA systems.</strong><br>One evolving engineering operation.</p><div class="closing-projects">'
    for name,sub in [('nand2tetris','A complete small stack'),('nand2mario','Compatibility and display'),('nand2doom','Memory and integration'),('nand2linux','An OS-capable platform')]:body+=f'<div class="closing-project"><strong>{name}</strong><small>{sub}</small></div>'
    body+='</div><div class="tag-row"><span class="tag">Intent</span><span class="tag">Autonomous execution</span><span class="tag">Build + verification</span><span class="tag">Review</span><span class="tag accent">Measured improvement</span></div><p class="closing-boundary">Demonstrated today: FPGA systems. ASIC work is exploratory. No fabricated silicon or tapeout claimed.</p>'
    return body+footer('How far can this engineering process scale?',11)

def source_label(url):
    if 'issues/308' in url:return 'Issue #308 / design decision'
    if 'pull/311#issuecomment-6044822052' in url:return 'PR #311 / performance evidence'
    if 'pull/311' in url:return 'PR #311 / final review'
    if 'AGENTS.md' in url:return 'Current issue-to-merge workflow'
    if 'issues/611' in url:return 'Issue #611 / reviewer policy'
    if 'source-lineage' in url:return 'Source lineage'
    if 'README' in url:return 'Showcase record' if 'showcase' in url else 'Project README'
    if '/wiki/tools/' in url:return 'Linux tooling specification'
    parent=url.split('/')[-2]
    filename=url.split('/')[-1]
    return parent.replace('-',' ').title()+' / '+filename.replace('.md','')

NAV=['Opening thesis','The whole factory','nand2tetris','nand2mario','nand2doom','nand2linux','Board demo','GitHub workflow','Measured improvement','Evidence & QA','The takeaway']
categories={1:'The story',3:'Four working systems',7:'The engineering operation',11:'Close'}
review_notes={1:'Opening promise: AI can coordinate a complete hardware engineering operation.',2:'Static workstream map. Replace with a final architectural visual after the story is approved.',3:'Static architecture placeholder. The feature inventory is intentionally denser than the narration.',4:'No game imagery embedded. Keep existing-game and no-audio boundaries visible.',5:'Static architecture placeholder. Clearly separate custom platform work from upstream software.',6:'Static architecture placeholder. Keep boot DMA, software lineage and input limits explicit.',7:'Proposed source selections only. No source footage edit or Hebrew audio transcription has been performed; source-only render smoke is separate QA.',8:'Static workflow map. Review policy shown is current, not a description of every historical PR.',9:'Show the improvement and its denominator together. Do not expand this into an overall-speed claim.',10:'Keep the four evidence types distinct; every claim stays tied to its context.',11:'End on engineering capability and the scaling question, not a claim of physical chip fabrication.'}

navigation=''
for scene in data['scenes']:
    n=scene['number']
    if n in categories:navigation+=f'<p class="nav-group">{categories[n]}</p>'
    navigation+=f'<a href="#scene-{n:02d}"><b>{n:02d}</b><span>{NAV[n-1]}</span></a>'

scenes=[]
for scene in data['scenes']:
    n=scene['number']
    cls='hero' if n==1 else ('project-frame' if n in PROJECTS else ('closing' if n==11 else ''))
    if n==1:body=hero()
    elif n==2:body=factory()
    elif n in PROJECTS:body=project(scene)
    elif n==7:body=demo(scene)
    elif n==8:body=workflow(scene)
    elif n==9:body=performance()
    elif n==10:body=evidence()
    else:body=closing()
    notes=''.join(f'<li>{e(note)}</li>' for note in scene['evidenceNotes'])
    # Always distinguish placeholder scope from evidence.
    visual=scene['placeholder'].replace('One issue card moving through the workflow','One issue card shown across the workflow')
    if n==7:visual+=' Linux typing shown so far is JTAG-injected; physical PS/2 console input is not established.'
    evidence_details=f'<p class="screen-note"><strong>Planned visual.</strong> {e(visual)}</p>'
    if notes:evidence_details+='<ul>'+notes+'</ul>'
    if scene['sources']:evidence_details+='<div class="evidence-links">'+''.join(f'<a href="{e(url)}" target="_blank" rel="noopener noreferrer">{e(source_label(url))} ↗</a>' for url in scene['sources'])+'</div>'
    if n==8:
        evidence_details+='<ul>'+''.join('<li><strong>'+e(group['title'])+':</strong> '+e(' · '.join(group['features']))+'</li>' for group in scene['featureGroups'])+'</ul>'
    scenes.append(f'''<section class="scene" id="scene-{n:02d}" aria-label="Scene {n}: {e(scene['title'])}"><div class="scene-bar"><div class="scene-meta"><span class="scene-number">SCENE {n:02d}</span><span>{e(NAV[n-1])}</span></div><span class="scene-time">{e(scene['timing'])} · {scene['durationSeconds']} s target</span></div><div class="scene-frame {cls}">{body}</div><div class="scene-notes"><details class="narration-details"><summary><span><strong>Spoken narration</strong><span class="words">{scene['spokenWordCount']} words{(' / voiceover within demo' if n==7 else '')}</span></span></summary><div class="note-content"><p class="narration">{e(scene['narration'])}</p></div></details><details><summary><span>Visual plan, evidence & boundaries</span></summary><div class="note-content">{evidence_details}</div></details></div><p class="review-note"><span>Review note</span>{e(review_notes[n])}</p></section>''')

css=(HERE/'style.css').read_text()
js=(HERE/'review.js').read_text()
page=f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="color-scheme" content="dark light"><meta name="description" content="A static, styled story and structure review for nand2anything: an AI-driven hardware engineering factory. Eleven scenes, narration and explicit placeholders; no video or animation."><title>nand2anything — Story & Structure</title><style>{css}</style></head>
<body><a class="skip" href="#main">Skip to storyboard</a><header class="masthead"><a class="wordmark" href="#main">nand2anything<span>.</span></a><div class="masthead-right"><span class="status">Story review · v01</span><button class="plain-button" id="toggle-narration" aria-pressed="false" type="button">Show narration</button></div></header><div class="layout"><aside class="sidebar" aria-label="Storyboard navigation"><details id="scene-navigation" open><summary>Jump to a scene</summary><p class="micro nav-title">The story / 11 scenes</p><nav class="nav-list">{navigation}</nav></details><div class="sidebar-foot"><strong>Story + structure first.</strong><br>Styled placeholders now.<br>Motion and video come later.<br><br>English · Chip / AI engineers<br>Target runtime: 8m 55s</div></aside><main class="main" id="main"><div class="document-intro"><div><div class="eyebrow">Editorial storyboard / review version</div><h1>The story, before the motion.</h1><p>Review the narrative, technical depth and visual direction. All diagrams and footage are placeholders. No video, voice generation or advanced animation.</p></div><div class="intro-number"><strong>08:55</strong><span>estimated total<br>11 scenes · {data['spokenWordCount']:,} spoken words</span></div></div>{''.join(scenes)}<section class="review-checklist" aria-labelledby="review-title"><div class="eyebrow">What to review now</div><h2 id="review-title">Get the story right. Then make it move.</h2><div class="review-questions"><div class="review-question"><b>01 / Framing</b><p>Does the opening communicate the whole engineering factory, rather than only design and verification?</p></div><div class="review-question"><b>02 / Technical depth</b><p>Do the four inventories show the right breadth while the narration stays selective and understandable?</p></div><div class="review-question"><b>03 / Flow & evidence</b><p>Does the sequence from working systems to orchestration, improvement and evidence feel convincing?</p></div></div></section><footer class="document-footer"><span>LOCAL HTML STORYBOARD · NO EXTERNAL DEPENDENCIES · NO MEDIA EMBEDDED</span><span>Timings are planning targets, not a final edit. <a href="#main">Back to top ↑</a></span></footer></main></div><script>{js}</script></body></html>'''
import sys
target=Path(sys.argv[1]) if len(sys.argv)>1 else HERE.parents[2]/'workdir'/'presentation'/'storyboard.html'
target.parent.mkdir(parents=True,exist_ok=True)
target.write_text(page)


print(json.dumps({'output':str(target),'bytes':target.stat().st_size,'scenes':len(scenes),'durationSeconds':data['durationSeconds'],'spokenWordCount':data['spokenWordCount']},indent=2))
