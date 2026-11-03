#!/usr/bin/env python3
"""Independent short-film timeline, exact male-voice cues and local render workflow."""
import argparse, copy, hashlib, json, math, subprocess, sys, wave
from pathlib import Path
from presentation import HERE, media_path, validate_cues

STORY=HERE/'data/short-story.json'
CUES=HERE/'data/short-narration.json'

def read(path):return json.loads(path.read_text())
def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def validate(story,manifest,media=False,source_digest=None):
    if not 120<=story['durationSeconds']<=180:raise ValueError('Short film must last 2–3 minutes')
    if manifest.get('voice')!=story['voice']['id'] or not manifest['voice'].startswith(('am_','bm_')):raise ValueError('Short draft requires its selected male English voice')
    if manifest.get('speed')!=story['voice']['speed']:raise ValueError('Narrator speed differs from short story configuration')
    if manifest.get('source_sha256')!=(source_digest or digest(STORY)):raise ValueError('Stale short narration source; prepare again after compatible edits')
    cursor=0
    for s in story['scenes']:
        if s['startSeconds']!=cursor:raise ValueError('Short timeline has a gap or overlap')
        cursor+=s['durationSeconds']
        clip=s['clip']
        if not isinstance(clip['trimBeforeSeconds'],(int,float)) or not math.isfinite(clip['trimBeforeSeconds']) or clip['trimBeforeSeconds']<0:raise ValueError('Clip trim must be finite and nonnegative')
        item=next(x for x in manifest['scenes'] if x['number']==s['number'])
        if len(s['beats'])!=len(item['cues']):raise ValueError('Each short beat must map to one exact sentence cue')
    if cursor!=story['durationSeconds']:raise ValueError('Short duration mismatch')
    validate_cues(story,manifest)
    if media:
        for item in manifest['scenes']:
            path=media_path(HERE/'public',item['path'])
            if digest(path)!=item['sha256']:raise ValueError('Short narrator audio hash changed')
            with wave.open(str(path),'rb') as w:
                if (w.getframerate(),w.getnchannels(),w.getsampwidth())!=(24000,1,2) or abs(w.getnframes()/24000-item['duration_seconds'])>.000001:raise ValueError('Invalid short narrator format/duration')
        for s in story['scenes']:
            clip=s['clip'];path=media_path(HERE/'public',clip['src'])
            duration=float(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration','-of','csv=p=0',str(path)],text=True))
            if clip['trimBeforeSeconds']+s['durationSeconds']>duration:raise ValueError(f'Source footage is too short for scene {s["number"]}')
    return len(story['scenes'])

def prepare_candidate(story,manifest):
    story=copy.deepcopy(story);manifest=copy.deepcopy(manifest);cursor=0
    for s in story['scenes']:
        item=next(x for x in manifest['scenes'] if x['number']==s['number'])
        s['startSeconds']=cursor;s['durationSeconds']=math.ceil(item['duration_seconds']+1.5)
        s['clip']['durationSeconds']=s['durationSeconds'];cursor+=s['durationSeconds']
    story['durationSeconds']=cursor
    story_bytes=(json.dumps(story,indent=2,ensure_ascii=False)+'\n').encode()
    manifest['generation_source_sha256']=manifest.get('generation_source_sha256',manifest['source_sha256'])
    manifest['source_sha256']=hashlib.sha256(story_bytes).hexdigest()
    for item in manifest['scenes']:item['target_seconds']=story['scenes'][item['number']-1]['durationSeconds']
    validate(story,manifest,True,source_digest=manifest['source_sha256'])
    return story,manifest,story_bytes

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('command',choices=['prepare','validate','render'])
    p.add_argument('--manifest',type=Path,default=HERE/'short-narration.local.json');p.add_argument('--media',action='store_true')
    p.add_argument('--output',type=Path,default=HERE/'../../workdir/presentation/short-final')
    p.add_argument('--styles',nargs='+',choices=['ShortFactory','ShortCinematic'],default=['ShortFactory','ShortCinematic'])
    a=p.parse_args();story=read(STORY)
    if a.command=='prepare':
        story,manifest,story_bytes=prepare_candidate(story,read(a.manifest))
        # captions() uses the long-story metadata validator, so export the same exact cue boundaries locally.
        def stamp(t):
            ms=round(t*1000);h,ms=divmod(ms,3600000);m,ms=divmod(ms,60000);s,ms=divmod(ms,1000);return f'{h:02}:{m:02}:{s:02},{ms:03}'
        blocks=[]
        by_number={item['number']:item for item in manifest['scenes']}
        for s in story['scenes']:
            item=by_number[s['number']]
            for c in item['cues']:blocks.append(f'{len(blocks)+1}\n{stamp(s["startSeconds"]+c["start_seconds"])} --> {stamp(s["startSeconds"]+c["end_seconds"])}\n{c["text"]}\n')
        # Validate all candidate inputs before replacing any canonical file.
        outputs={STORY:story_bytes,CUES:(json.dumps(manifest,indent=2)+'\n').encode(),HERE/'data/short-narration.srt':'\n'.join(blocks).encode()}
        for path,data in outputs.items():path.with_suffix(path.suffix+'.tmp').write_bytes(data)
        for path in outputs:path.with_suffix(path.suffix+'.tmp').replace(path)
    manifest=read(CUES);validate(story,manifest,a.media or a.command=='render')
    print(f'Validated {len(story["scenes"])} short scenes / {story["durationSeconds"]} seconds',flush=True)
    if a.command=='render':
        output=a.output.resolve();output.mkdir(parents=True,exist_ok=True)
        props=output/'props.local.json';props.write_text(json.dumps({'narrationEnabled':True,'mediaEnabled':True,'motion':True}))
        files=[*sorted((HERE/'src').rglob('*')),*sorted((HERE/'data').rglob('*')),HERE/'package-lock.json']
        hashes={str(f.relative_to(HERE)):digest(f) for f in files if f.is_file()}
        media={i['path']:digest(media_path(HERE/'public',i['path'])) for i in manifest['scenes']}
        media.update({s['clip']['src']:digest(media_path(HERE/'public',s['clip']['src'])) for s in story['scenes']})
        props_hash=digest(props)
        receipt={'props_sha256':props_hash,'source_sha256':hashes,'media_sha256':media,'duration_seconds':story['durationSeconds'],'renders':[]}
        for style in a.styles:
            if digest(props)!=props_hash:raise ValueError('Render props changed')
            video=output/f'{style}.mp4';cmd=['npx','remotion','render','src/index.tsx',style,str(video),'--props='+str(props),'--concurrency=2','--offthreadvideo-cache-size-in-bytes=134217728','--offthreadvideo-threads=1','--timeout=120000','--crf=23','--x264-preset=fast','--audio-bitrate=128k']
            with (output/f'{style}.log').open('w') as log:subprocess.run(cmd,cwd=HERE,stdout=log,stderr=subprocess.STDOUT,check=True)
            if digest(props)!=props_hash:raise ValueError('Render props changed during export')
            if hashes!={str(f.relative_to(HERE)):digest(f) for f in files if f.is_file()} or any(digest(media_path(HERE/'public',name))!=h for name,h in media.items()):raise ValueError('Inputs changed while rendering')
            receipt['renders'].append({'style':style,'filename':video.name,'sha256':digest(video),'bytes':video.stat().st_size,'command':cmd});(output/'render-manifest.local.json').write_text(json.dumps(receipt,indent=2)+'\n')
            print(f'Rendered {style}',flush=True)
if __name__=='__main__':main()
