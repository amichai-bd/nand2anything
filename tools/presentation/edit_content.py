#!/usr/bin/env python3
"""Refresh editable story metadata, adopt measured narration, and export captions."""
import argparse
import copy
import hashlib
import json
import math
import wave
from pathlib import Path
from presentation import HERE, media_path, validate, validate_cues


def story_metadata(story):
    result=copy.deepcopy(story);cursor=0
    def clock(value):
        value=round(value)
        return f'{value//60}:{value%60:02d}'
    for index,scene in enumerate(result['scenes'],1):
        duration=scene['durationSeconds']
        if not isinstance(duration,(int,float)) or not math.isfinite(duration) or duration<=0:
            raise ValueError('Scene duration must be finite and positive')
        scene['number']=index;scene['startSeconds']=cursor
        scene['spokenWordCount']=len(scene['narration'].split())
        scene['timing']=f'{clock(cursor)}–{clock(cursor+duration)}'
        if scene.get('narrationSegments') and ' '.join(s['text'].strip() for s in scene['narrationSegments'])!=scene['narration'].strip():
            raise ValueError('Update montage narration and its segment texts together')
        cursor+=duration
    result['durationSeconds']=cursor;result['targetDuration']=clock(cursor)
    result['spokenWordCount']=sum(s['spokenWordCount'] for s in result['scenes'])
    validate(result)
    return result


def merge_partial(base,partial):
    for key in ['engine','voice','speed','sample_rate','model_sha256','voices_sha256']:
        if base.get(key)!=partial.get(key):
            raise ValueError(f'Partial narration changes {key}; regenerate all scenes')
    merged=copy.deepcopy(partial)
    entries={s['number']:copy.deepcopy(s) for s in base['scenes']}
    for entry in entries.values():entry.setdefault('generation_source_sha256',base.get('source_sha256'))
    seen=set()
    for scene in partial['scenes']:
        if scene['number'] in seen or scene['number'] not in entries:
            raise ValueError('Partial manifest has duplicate or unknown scenes')
        seen.add(scene['number']);entry=copy.deepcopy(scene)
        entry.setdefault('generation_source_sha256',partial.get('source_sha256'))
        entries[scene['number']]=entry
    if not seen:raise ValueError('Partial manifest contains no scenes')
    merged['scenes']=[entries[number] for number in sorted(entries)]
    return merged


def adopt(story_bytes,manifest,reconcile=False):
    story=json.loads(story_bytes);validate(story);validate_cues(story,manifest)
    digest=hashlib.sha256(story_bytes).hexdigest()
    recorded=manifest.get('timeline_source_sha256',manifest.get('source_sha256'))
    if recorded!=digest and not reconcile:
        raise ValueError('Story changed since narration generation. Regenerate speech, or use --reconcile-unchanged-text only for unchanged narration and compatible timing.')
    result=copy.deepcopy(manifest)
    result['timeline_source_sha256']=digest
    for entry in result['scenes']:
        scene=story['scenes'][entry['number']-1]
        entry['target_seconds']=scene['durationSeconds']
    return result


def captions(story,manifest):
    validate(story);validate_cues(story,manifest)
    def stamp(value):
        ms=round(value*1000);hours,ms=divmod(ms,3600000);minutes,ms=divmod(ms,60000);seconds,ms=divmod(ms,1000)
        return f'{hours:02d}:{minutes:02d}:{seconds:02d},{ms:03d}'
    starts={s['number']:s['startSeconds'] for s in story['scenes']};blocks=[]
    for scene in sorted(manifest['scenes'],key=lambda s:s['number']):
        for cue in scene['cues']:
            start=starts[scene['number']]+cue['start_seconds'];end=starts[scene['number']]+cue['end_seconds']
            # Entire measured sentence/clause; do not invent word timings.
            blocks.append(f'{len(blocks)+1}\n{stamp(start)} --> {stamp(end)}\n{cue["text"]}\n')
    return '\n'.join(blocks)


def verify_wavs(manifest):
    for scene in manifest['scenes']:
        path=media_path(HERE/'public',scene['path'])
        if hashlib.sha256(path.read_bytes()).hexdigest()!=scene['sha256']:
            raise ValueError(f'WAV hash differs for scene {scene["number"]}')
        with wave.open(str(path),'rb') as wav:
            if (wav.getframerate(),wav.getnchannels(),wav.getsampwidth())!=(24000,1,2):
                raise ValueError('Expected 24 kHz mono PCM16 narrator')
            if abs(wav.getnframes()/24000-scene['duration_seconds'])>0.000001:
                raise ValueError('WAV duration differs from measured cue manifest')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('command',choices=['sync-story','adopt-narration','export-captions'])
    p.add_argument('--manifest',type=Path,default=HERE/'data/narration-cues.json')
    p.add_argument('--merge-existing',action='store_true',help='Merge a separate partial manifest with unchanged verified entries in data/narration-cues.json')
    p.add_argument('--reconcile-unchanged-text',action='store_true',help='Explicitly rebind unchanged speech to compatible story/timeline edits; text and bounds still validated')
    a=p.parse_args();story_path=HERE/'data/story.json'
    if a.command=='sync-story':
        updated=story_metadata(json.loads(story_path.read_text()))
        story_path.write_text(json.dumps(updated,indent=2,ensure_ascii=False)+'\n')
        print(f'Refreshed {len(updated["scenes"])} scenes, {updated["durationSeconds"]} seconds. Regenerate/adopt narration before rendering.');return
    raw=story_path.read_bytes();story=json.loads(raw);manifest=json.loads(a.manifest.read_text())
    if a.merge_existing:
        if a.command!='adopt-narration':raise ValueError('--merge-existing requires adopt-narration')
        manifest=merge_partial(json.loads((HERE/'data/narration-cues.json').read_text()),manifest)
    manifest=adopt(raw,manifest,a.reconcile_unchanged_text)
    if a.command=='adopt-narration':
        verify_wavs(manifest)
        (HERE/'data/narration-cues.json').write_text(json.dumps(manifest,indent=2,ensure_ascii=False)+'\n')
    (HERE/'data/narration.srt').write_text(captions(story,manifest),encoding='utf-8')
    print('Refreshed measured captions'+(' and verified narrator manifest' if a.command=='adopt-narration' else ''))


if __name__=='__main__':main()
