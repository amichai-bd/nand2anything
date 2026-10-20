#!/usr/bin/env python3
"""Render selected narrated styles sequentially with bounded decode memory."""
import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from presentation import HERE, DEFAULT_OUTPUT, load, media_path, validate, validate_media, validate_cues, validate_cue_source


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--props',type=Path,default=HERE/'props.example.json')
    p.add_argument('--styles',nargs='+',choices=['Technical','ChipFactory','Cinematic'],default=['Technical','ChipFactory','Cinematic'])
    p.add_argument('--output',type=Path,default=DEFAULT_OUTPUT)
    p.add_argument('--qa',action='store_true',help='Also check decoded audio and extract boundary frames; requires numpy')
    a=p.parse_args();a.output=a.output.resolve();a.output.mkdir(parents=True,exist_ok=True)
    story=load('story.json');validate(story);validate_cues(story,load('narration-cues.json'));validate_cue_source(load('narration-cues.json'))
    props_bytes=a.props.read_bytes();props=json.loads(props_bytes);validate_media(story,props,HERE/'public')
    files=[*sorted((HERE/'src').rglob('*')),*sorted((HERE/'data').rglob('*')),HERE/'package-lock.json']
    hashes={str(f.relative_to(HERE)):hashlib.sha256(f.read_bytes()).hexdigest() for f in files if f.is_file()}
    media_names={x['src'] for x in props.get('narration',{}).values()}|{x['src'] for clips in props.get('clips',{}).values() for x in clips}
    media_hashes={name:hashlib.sha256(media_path(HERE/'public',name).read_bytes()).hexdigest() for name in sorted(media_names)}
    manifest={'media_sha256':media_hashes,'source_sha256':hashes,'props_sha256':hashlib.sha256(props_bytes).hexdigest(),'duration_seconds':story['durationSeconds'],'renders':[]}
    def check_props():
        if hashlib.sha256(a.props.read_bytes()).hexdigest()!=manifest['props_sha256']:raise RuntimeError('Props changed during render/QA; restart with stable input')
    for style in a.styles:
        check_props()
        current={str(f.relative_to(HERE)):hashlib.sha256(f.read_bytes()).hexdigest() for f in files if f.is_file()}
        if current!=hashes:raise RuntimeError('Source changed between styles; restart with a stable snapshot')
        out=a.output/f'{style}.mp4'
        cmd=['npx','remotion','render','src/index.tsx',style,str(out),'--props='+str(a.props.resolve()),'--concurrency=2','--offthreadvideo-cache-size-in-bytes=134217728','--offthreadvideo-threads=1','--timeout=120000','--crf=23','--x264-preset=fast','--audio-bitrate=128k']
        with (a.output/f'{style}.log').open('w') as log:subprocess.run(cmd,cwd=HERE,stdout=log,stderr=subprocess.STDOUT,check=True)
        current={str(f.relative_to(HERE)):hashlib.sha256(f.read_bytes()).hexdigest() for f in files if f.is_file()}
        if current!=hashes:raise RuntimeError('Source changed during render; receipt cannot establish an exact snapshot')
        for name,expected in media_hashes.items():
            if hashlib.sha256(media_path(HERE/'public',name).read_bytes()).hexdigest()!=expected:raise RuntimeError('Private media changed during render')
        check_props()
        record={'style':style,'filename':out.name,'sha256':hashlib.sha256(out.read_bytes()).hexdigest(),'bytes':out.stat().st_size,'command':cmd}
        manifest['renders'].append(record)
        if a.qa:subprocess.run([sys.executable,str(HERE/'qa_render.py'),str(out),'--props',str(a.props.resolve()),'--output',str(a.output/f'{style}-qa'),'--frames'],check=True)
        check_props()
        (a.output/'render-manifest.local.json').write_text(json.dumps(manifest,indent=2)+'\n')
        print(f'Rendered {style}: {out}',flush=True)

if __name__=='__main__':main()
