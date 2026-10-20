#!/usr/bin/env python3
"""Validate presentation data or create a portable, offline story-review HTML."""
from __future__ import annotations
import argparse
import html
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
    for key, audio in props.get('narration', {}).items():
        if key not in scenes:
            raise ValueError('Unknown narration scene')
        actual = duration(media_path(public, audio['src']))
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
    if args.props:
        validate_media(story, json.loads(args.props.read_text()), HERE / 'public')
    if args.command == 'review':
        import subprocess, sys
        subprocess.run([sys.executable, str(HERE / 'review' / 'build_storyboard.py'), str(args.output)], check=True)
    print(f'Validated {len(story["scenes"])} scenes, {seconds} seconds')


if __name__ == '__main__':
    main()
