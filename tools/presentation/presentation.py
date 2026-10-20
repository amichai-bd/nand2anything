#!/usr/bin/env python3
"""Validate presentation data or create a portable, offline story-review HTML."""
from __future__ import annotations
import argparse
import html
import hashlib
import json
import math
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_OUTPUT = HERE.parents[1] / 'workdir' / 'presentation'


def load(name):
    return json.loads((HERE / 'data' / name).read_text(encoding='utf-8'))


def validate(story):
    scenes = story['scenes']
    if not scenes:
        raise ValueError('No scenes')
    cursor = 0
    for expected, scene in enumerate(scenes, 1):
        if scene['number'] != expected:
            raise ValueError('Scene numbers must be unique and contiguous')
        duration = scene['durationSeconds']
        if not isinstance(duration, (int, float)) or not math.isfinite(duration) or duration <= 0:
            raise ValueError('Durations must be finite and positive')
        if scene['startSeconds'] != cursor:
            raise ValueError('Timeline contains a gap or overlap')
        if not scene['title'] or not scene['narration']:
            raise ValueError('Every scene needs a title and narration')
        if scene['spokenWordCount'] != len(scene['narration'].split()):
            raise ValueError('Stale spoken word count')
        for source in scene['sources']:
            if not source.startswith('https://'):
                raise ValueError('Source links must be HTTPS')
        cursor += duration
    if cursor != story['durationSeconds'] or cursor > 600:
        raise ValueError('Duration must match the timeline and remain within ten minutes')
    if sum(s['spokenWordCount'] for s in scenes) != story['spokenWordCount']:
        raise ValueError('Stale total word count')
    return cursor


def media_path(public, name):
    path = Path(name)
    if not name or path.is_absolute() or '..' in path.parts or ':' in name or '\\' in name:
        raise ValueError('Media must be relative to public/')
    target = (public / path).resolve()
    if not target.is_relative_to(public.resolve()):
        raise ValueError('Media escapes public/')
    if not target.is_file():
        raise ValueError(f'Missing local media: {name}')
    return target


def story_snapshot(story):
    return [{key:scene[key] for key in ['number','startSeconds','durationSeconds','narration']} for scene in story['scenes']]


def manifest_fingerprint(manifest):
    return hashlib.sha256(json.dumps(manifest,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()


def cue_props(entry):
    return [{'id':c['id'],'startSeconds':c['start_seconds'],'endSeconds':c['end_seconds'],'text':c['text']} for c in entry['cues']]


def validate_cue_source(manifest):
    expected=hashlib.sha256((HERE/'data/story.json').read_bytes()).hexdigest()
    if manifest.get('timeline_source_sha256',manifest.get('source_sha256'))!=expected:
        raise ValueError('Stale story/cue source binding; regenerate or explicitly reconcile unchanged narration with edit_content.py')


def validate_media(story, props, public):
    """Check real durations with ffprobe before rendering optional local assets."""
    import subprocess
    def duration(path):
        output = subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'json', str(path)], text=True)
        value = float(json.loads(output)['format']['duration'])
        if not math.isfinite(value) or value <= 0:
            raise ValueError('Invalid media duration')
        return value
    scenes = {str(s['number']): s for s in story['scenes']}
    canonical={}
    if props.get('narration'):
        manifest=load('narration-cues.json');validate_cues(story,manifest);validate_cue_source(manifest)
        if props.get('storyRevision')!=story_snapshot(story):
            raise ValueError('Stale story props; run prepare_media.py after adopting narration')
        if props.get('narrationManifestSha256')!=manifest_fingerprint(manifest):
            raise ValueError('Stale narration props; run prepare_media.py with the adopted manifest')
        canonical={str(entry['number']):entry for entry in manifest['scenes']}
    for key, audio in props.get('narration', {}).items():
        if key not in scenes:
            raise ValueError('Unknown narration scene')
        entry=canonical[key]
        if audio.get('sha256')!=entry['sha256'] or props.get('narrationCues',{}).get(key)!=cue_props(entry):
            raise ValueError('Stale audio hash or cue mapping in prepared props')
        audio_path=media_path(public,audio['src'])
        if hashlib.sha256(audio_path.read_bytes()).hexdigest()!=entry['sha256']:
            raise ValueError('Narration file changed after preparation; regenerate/adopt its own measured cues')
        actual = duration(audio_path)
        declared = audio['durationSeconds']
        if not isinstance(declared, (int,float)) or not math.isfinite(declared) or abs(actual-declared) > .1 or actual > scenes[key]['durationSeconds']:
            raise ValueError('Narration duration mismatch or scene overrun')
    for key, clips in props.get('clips', {}).items():
        if key != '7':
            raise ValueError('Footage must use demo scene 7')
        end = 0
        for clip in sorted(clips, key=lambda item: item['offsetSeconds']):
            start, length, trim = (clip[k] for k in ['offsetSeconds','durationSeconds','trimBeforeSeconds'])
            if not all(isinstance(v,(float,int)) and math.isfinite(v) for v in (start,length,trim)) or start < end or length <= 0 or trim < 0 or start+length > scenes[key]['durationSeconds']:
                raise ValueError('Clip overlaps or exceeds scene')
            if trim+length > duration(media_path(public,clip['src']))+.02:
                raise ValueError('Clip trim exceeds source')
            end = start+length


def validate_cues(story, manifest):
    """Recorded sample boundaries must reconstruct canonical narration exactly."""
    scenes={s['number']:s for s in story['scenes']}
    if manifest.get('sample_rate') != 24000:
        raise ValueError('Expected 24000 Hz narration cue clock')
    if len(manifest['scenes']) != len(scenes) or {item['number'] for item in manifest['scenes']} != set(scenes):
        raise ValueError('Cue manifest must cover every scene')
    ids=set()
    for item in manifest['scenes']:
        scene=scenes[item['number']]
        if not math.isfinite(item['duration_seconds']) or item['duration_seconds'] <= 0 or item['duration_seconds'] > scene['durationSeconds']:
            raise ValueError('Narration exceeds scene')
        if ' '.join(c['text'] for c in item['cues']) != scene['narration']:
            raise ValueError('Cue text differs from canonical narration')
        segments=scene.get('narrationSegments',[])
        if segments:
            recorded=item.get('segments',[])
            if len(recorded)!=len(segments):raise ValueError('Montage segment count changed; regenerate narration')
            for index,(segment,evidence) in enumerate(zip(segments,recorded)):
                if segment['offsetSeconds']!=evidence['offset_seconds'] or segment['durationSeconds']!=evidence['slot_seconds']:
                    raise ValueError('Montage speech slots changed; regenerate narration')
                cues=[c for c in item['cues'] if c.get('segment_index')==index]
                if ' '.join(c['text'] for c in cues)!=segment['text'] or any(c['start_seconds']<segment['offsetSeconds'] or c['end_seconds']>segment['offsetSeconds']+segment['durationSeconds'] for c in cues):
                    raise ValueError('Montage cue text or bounds differ from its segment')
        end=0
        for cue in item['cues']:
            start,stop=cue['start_seconds'],cue['end_seconds']
            if not all(math.isfinite(v) for v in [start,stop]) or start < end or stop <= start or stop > item['duration_seconds']:
                raise ValueError('Cue boundaries overlap or exceed audio')
            if cue['id'] in ids:
                raise ValueError('Duplicate cue ID')
            ids.add(cue['id'])
            for name,value in [('start',start),('end',stop)]:
                if abs(cue[name+'_sample']/manifest['sample_rate']-value) > 0.000001:
                    raise ValueError('Cue sample and second offsets disagree')
            end=stop
    return len(ids)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['validate', 'review'])
    parser.add_argument('--output', type=Path, default=DEFAULT_OUTPUT / 'storyboard.html')
    parser.add_argument('--props', type=Path, help='Optional local Remotion props; requires ffprobe')
    args = parser.parse_args()
    story = load('story.json')
    seconds = validate(story)
    validate_cues(story, load('narration-cues.json'))
    validate_cue_source(load('narration-cues.json'))
    if args.props:
        validate_media(story, json.loads(args.props.read_text()), HERE / 'public')
    if args.command == 'review':
        import subprocess, sys
        subprocess.run([sys.executable, str(HERE / 'review' / 'build_storyboard.py'), str(args.output)], check=True)
    print(f'Validated {len(story["scenes"])} scenes, {seconds} seconds')


if __name__ == '__main__':
    main()
