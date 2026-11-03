#!/usr/bin/env python3
"""Create local muted, frame-accurate excerpts for efficient repeated video rendering.

Original files remain untouched. Derived media and receipt are private/ignored.
"""
import argparse
import hashlib
import json
import subprocess
from pathlib import Path
from presentation import HERE, load, media_path, validate_media


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--props',type=Path,required=True)
    p.add_argument('--output',type=Path,default=Path('props.optimized.local.json'))
    a=p.parse_args();props=json.loads(a.props.read_text());public=HERE/'public'
    validate_media(load('story.json'),props,public)
    destination=public/'excerpts';destination.mkdir(exist_ok=True)
    if not destination.resolve().is_relative_to(public.resolve()):raise ValueError('Derived destination escapes public')
    inputs={media_path(public,c['src']) for clips in props['clips'].values() for c in clips}
    outputs={(destination/f'scene-{scene}-clip-{i+1:02d}.mp4').resolve() for scene,clips in props['clips'].items() for i,_ in enumerate(clips)}
    if inputs & outputs:raise ValueError('Derived output would overwrite an input clip; use original props')
    records=[]
    for scene,clips in props['clips'].items():
        for i,clip in enumerate(clips):
            source=media_path(public,clip['src'])
            name=f'scene-{scene}-clip-{i+1:02d}.mp4';out=destination/name
            if source==out:raise ValueError('Never overwrite an input clip')
            command=['ffmpeg','-hide_banner','-nostdin','-y','-ss',str(clip['trimBeforeSeconds']),'-i',str(source),'-t',str(clip['durationSeconds']),'-an','-c:v','libx264','-preset','fast','-crf','18','-r','30','-pix_fmt','yuv420p','-movflags','+faststart',str(out)]
            subprocess.run(command,check=True,capture_output=True)
            records.append({'source':clip['src'],'source_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),'trim_before_seconds':clip['trimBeforeSeconds'],'duration_seconds':clip['durationSeconds'],'output':'excerpts/'+name,'output_sha256':hashlib.sha256(out.read_bytes()).hexdigest(),'video_crf':18,'fps':30,'source_audio_removed':True})
            clip['src']='excerpts/'+name;clip['trimBeforeSeconds']=0
    validate_media(load('story.json'),props,public)
    a.output.write_text(json.dumps(props,indent=2)+'\n')
    (destination/'receipt.local.json').write_text(json.dumps(records,indent=2)+'\n')
    print(f'Prepared {len(records)} private excerpts; original files unchanged. Props: {a.output}')

if __name__=='__main__':main()
