#!/usr/bin/env python3
"""Merge generated narration/cues into local Remotion props without copying footage."""
import argparse
import hashlib
import json
from pathlib import Path
from presentation import load, media_path, validate_cues, validate_media


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest',type=Path,default=Path('data/narration-cues.json'))
    parser.add_argument('--base',type=Path,help='Existing local props containing optional private footage selections')
    parser.add_argument('--output',type=Path,default=Path('props.local.json'))
    args=parser.parse_args()
    manifest=json.loads(args.manifest.read_text())
    story=load('story.json');validate_cues(story,manifest)
    props=json.loads(args.base.read_text()) if args.base else {'motion':True,'clips':{}}
    props['narration']={};props['narrationCues']={}
    public=Path(__file__).resolve().parent/'public'
    for scene in manifest['scenes']:
        key=str(scene['number']);path=media_path(public,scene['path'])
        if hashlib.sha256(path.read_bytes()).hexdigest()!=scene['sha256']:
            raise ValueError(f'Audio hash mismatch for scene {key}; use its own generated cue manifest')
        props['narration'][key]={'src':scene['path'],'durationSeconds':scene['duration_seconds']}
        props['narrationCues'][key]=[{'id':c['id'],'startSeconds':c['start_seconds'],'endSeconds':c['end_seconds'],'text':c['text']} for c in scene['cues']]
    validate_media(story,props,public)
    args.output.write_text(json.dumps(props,indent=2)+'\n')
    print(f'Prepared {len(manifest["scenes"])} narrated scenes: {args.output}')

if __name__=='__main__':main()
