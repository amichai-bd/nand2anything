#!/usr/bin/env python3
"""Merge generated narration/cues into local Remotion props without copying footage."""
import argparse
import hashlib
import json
from pathlib import Path
from presentation import load, media_path, validate_cues, validate_media, validate_cue_source, story_snapshot, manifest_fingerprint, cue_props


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest',type=Path,default=Path('data/narration-cues.json'))
    parser.add_argument('--base',type=Path,help='Existing local props containing optional private footage selections')
    parser.add_argument('--output',type=Path,default=Path('props.local.json'))
    args=parser.parse_args()
    manifest=json.loads(args.manifest.read_text())
    story=load('story.json');validate_cues(story,manifest);validate_cue_source(manifest)
    if manifest!=load('narration-cues.json'):raise ValueError('Adopt this manifest with edit_content.py before preparing props')
    props=json.loads(args.base.read_text()) if args.base else {'motion':True,'clips':{}}
    props['narration']={};props['narrationCues']={}
    props['storyRevision']=story_snapshot(story)
    props['narrationManifestSha256']=manifest_fingerprint(manifest)
    public=Path(__file__).resolve().parent/'public'
    for scene in manifest['scenes']:
        key=str(scene['number']);path=media_path(public,scene['path'])
        if hashlib.sha256(path.read_bytes()).hexdigest()!=scene['sha256']:
            raise ValueError(f'Audio hash mismatch for scene {key}; use its own generated cue manifest')
        props['narration'][key]={'src':scene['path'],'durationSeconds':scene['duration_seconds'],'sha256':scene['sha256']}
        props['narrationCues'][key]=cue_props(scene)
    validate_media(story,props,public)
    args.output.write_text(json.dumps(props,indent=2)+'\n')
    print(f'Prepared {len(manifest["scenes"])} narrated scenes: {args.output}')

if __name__=='__main__':main()
