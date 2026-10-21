#!/usr/bin/env python3
"""Independent 3–4 minute films: sample-exact cues, frame timing, and local renders."""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import subprocess
import wave
from pathlib import Path

from presentation import HERE, media_path, validate_cues
from sample_exact_audio import assemble_narration, remux_video

STORY = HERE / 'data/medium-story.json'
CUES = HERE / 'data/medium-narration.json'
FPS = 30
SAMPLE_RATE = 24000
FINAL_HOLD_SECONDS = 0.5
MIN_TRANSITION_GAP = 0.3
MAX_TRANSITION_GAP = 0.75
STYLES = ('MediumFactory', 'MediumCinematic')


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def digest(path):
    checksum = hashlib.sha256()
    with Path(path).open('rb') as source:
        for block in iter(lambda: source.read(1024 * 1024), b''):
            checksum.update(block)
    return checksum.hexdigest()


def finite_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def frames(seconds, label='Timeline value'):
    if not finite_number(seconds) or seconds < 0:
        raise ValueError(f'{label} must be finite and nonnegative')
    count = round(seconds * FPS)
    if not math.isclose(count, seconds * FPS, rel_tol=0, abs_tol=0.000001):
        raise ValueError(f'{label} must be aligned to {FPS} fps')
    return count


def audio_samples(seconds):
    if not finite_number(seconds) or seconds <= 0:
        raise ValueError('Narration duration must be finite and positive')
    count = round(seconds * SAMPLE_RATE)
    if abs(count / SAMPLE_RATE - seconds) > 0.000001:
        raise ValueError('Narration duration must match the 24000 Hz sample clock')
    return count


def transition_gaps(story, manifest):
    """Measure last sentence end to next first sentence start, not scene padding."""
    by_number = {entry['number']: entry for entry in manifest['scenes']}
    results = []
    for previous, following in zip(story['scenes'], story['scenes'][1:]):
        last = by_number[previous['number']]['cues'][-1]
        first = by_number[following['number']]['cues'][0]
        end = previous['startSeconds'] + last['end_sample'] / SAMPLE_RATE
        start = following['startSeconds'] + first['start_sample'] / SAMPLE_RATE
        results.append({
            'from_scene': previous['number'], 'to_scene': following['number'],
            'previous_last_cue': last['id'], 'next_first_cue': first['id'],
            'previous_cue_end_seconds': end, 'next_cue_start_seconds': start,
            'gap_seconds': start - end,
        })
    return results


def validate(story, manifest, media=False, source_digest=None):
    duration = story['durationSeconds']
    if not finite_number(duration) or not 180 <= duration <= 240:
        raise ValueError('Medium film must last 3–4 minutes (180–240 seconds)')
    if len(story['scenes']) != 9:
        raise ValueError('Medium film requires nine scenes')
    if manifest.get('voice') != story['voice']['id'] or manifest.get('voice') != 'am_michael':
        raise ValueError('Medium film requires the selected male English voice am_michael')
    speed = story['voice']['speed']
    if not finite_number(speed) or not 0 < speed < 1.5 or manifest.get('speed') != speed:
        raise ValueError('Narrator speed must match the medium story and be slower than the short film')
    if manifest.get('source_sha256') != (source_digest or digest(STORY)):
        raise ValueError('Stale medium narration source; prepare again after compatible edits')
    items = manifest.get('scenes', [])
    expected_numbers = list(range(1, 10))
    if [scene['number'] for scene in story['scenes']] != expected_numbers:
        raise ValueError('Medium scene numbers must be unique, ordered, and contiguous')
    if len(items) != 9 or {item['number'] for item in items} != set(expected_numbers):
        raise ValueError('Cue manifest must cover every medium scene exactly once')
    by_number = {item['number']: item for item in items}
    scene_speeds = story['voice'].get('sceneSpeeds', {})
    if not isinstance(scene_speeds, dict) or any(key not in {str(n) for n in expected_numbers} for key in scene_speeds):
        raise ValueError('Scene speed overrides must identify existing medium scenes')
    cursor = 0
    for scene in story['scenes']:
        if frames(scene['startSeconds'], 'Scene start') != cursor:
            raise ValueError('Medium timeline has a gap or overlap')
        count = frames(scene['durationSeconds'], 'Scene duration')
        if count <= 0:
            raise ValueError('Scene duration must be positive')
        cursor += count
        clip = scene['clip']
        if not finite_number(clip['trimBeforeSeconds']) or clip['trimBeforeSeconds'] < 0:
            raise ValueError('Clip trim must be finite and nonnegative')
        if frames(clip['durationSeconds'], 'Clip duration') != count:
            raise ValueError('Clip duration must cover its complete scene')
        item = by_number[scene['number']]
        effective_speed = scene_speeds.get(str(scene['number']), speed)
        if not finite_number(effective_speed) or not 0 < effective_speed < 1.5:
            raise ValueError('Each scene speed must be finite, positive, and slower than the short film')
        if scene_speeds and any(key not in item for key in ('voice', 'speed', 'source_sha256_at_synthesis')):
            raise ValueError('Per-scene speed overrides require explicit voice, speed, and synthesis-source provenance')
        if item.get('speed', speed) != effective_speed or item.get('voice', manifest['voice']) != manifest['voice']:
            raise ValueError(f'Wrong voice or speed provenance for medium scene {scene["number"]}')
        if 'source_sha256_at_synthesis' in item:
            synthesis_hash = item['source_sha256_at_synthesis']
            if not isinstance(synthesis_hash, str) or len(synthesis_hash) != 64 or any(char not in '0123456789abcdef' for char in synthesis_hash):
                raise ValueError('Invalid per-scene synthesis-source hash')
        if not item.get('cues') or len(scene['beats']) != len(item['cues']):
            raise ValueError('Each medium beat must map to one exact sentence cue')
        if not item['path'].startswith('voice-medium/'):
            raise ValueError('Medium narration must use separate voice-medium assets')
        samples = audio_samples(item['duration_seconds'])
        if item.get('duration_samples', samples) != samples:
            raise ValueError('Narration sample count differs from its measured duration')
        for cue in item['cues']:
            if any(not isinstance(cue[key], int) or isinstance(cue[key], bool) for key in ('start_sample', 'end_sample')):
                raise ValueError('Cue sample boundaries must be exact integer sample offsets')
        if 'target_seconds' in item and frames(item['target_seconds']) != count:
            raise ValueError('Narration target differs from its scene')
    if cursor != frames(duration, 'Film duration'):
        raise ValueError('Medium duration mismatch')
    validate_cues(story, manifest)
    for gap in transition_gaps(story, manifest):
        if not MIN_TRANSITION_GAP - 1e-9 <= gap['gap_seconds'] <= MAX_TRANSITION_GAP + 1e-9:
            raise ValueError(f'Scene {gap["from_scene"]} → {gap["to_scene"]} cue-to-cue gap '
                             f'{gap["gap_seconds"]:.6f}s is outside 0.30–0.75s')
    if media:
        for item in items:
            path = media_path(HERE / 'public', item['path'])
            if digest(path) != item['sha256']:
                raise ValueError('Medium narrator audio hash changed')
            with wave.open(str(path), 'rb') as audio:
                if (audio.getframerate(), audio.getnchannels(), audio.getsampwidth()) != (SAMPLE_RATE, 1, 2):
                    raise ValueError('Invalid medium narrator format; expected 24000 Hz mono PCM16')
                if audio.getnframes() != audio_samples(item['duration_seconds']):
                    raise ValueError('Invalid medium narrator duration')
        clip_durations = {}
        for scene in story['scenes']:
            clip = scene['clip']
            path = media_path(HERE / 'public', clip['src'])
            if path not in clip_durations:
                probe = json.loads(subprocess.check_output([
                    'ffprobe', '-v', 'error', '-show_entries', 'format=duration:stream=codec_type',
                    '-of', 'json', str(path)], text=True))
                seconds = float(probe['format']['duration'])
                if not finite_number(seconds) or seconds <= 0 or not any(
                        stream['codec_type'] == 'video' for stream in probe.get('streams', [])):
                    raise ValueError('Invalid source video duration or missing video stream')
                clip_durations[path] = seconds
            if clip['trimBeforeSeconds'] + scene['durationSeconds'] > clip_durations[path] + 0.000001:
                raise ValueError(f'Source footage is too short for scene {scene["number"]}')
    return len(story['scenes'])


def prepare_candidate(story, manifest):
    """Validate all measured inputs before adopting a new medium-only timeline."""
    story = copy.deepcopy(story)
    manifest = copy.deepcopy(manifest)
    items = manifest.get('scenes', [])
    by_number = {item['number']: item for item in items}
    if len(by_number) != len(items) or set(by_number) != {scene['number'] for scene in story['scenes']}:
        raise ValueError('Cue manifest must cover every medium scene exactly once')
    cursor = 0
    for index, scene in enumerate(story['scenes']):
        item = by_number[scene['number']]
        samples = audio_samples(item['duration_seconds'])
        # Integer arithmetic prevents rounded manifest seconds from adding a frame.
        count = (samples * FPS + SAMPLE_RATE - 1) // SAMPLE_RATE
        if index == len(story['scenes']) - 1:
            count += frames(FINAL_HOLD_SECONDS)
        scene['startSeconds'] = cursor / FPS
        scene['durationSeconds'] = count / FPS
        scene['clip']['durationSeconds'] = count / FPS
        cursor += count
        item['duration_seconds'] = samples / SAMPLE_RATE
        item['duration_samples'] = samples
        item['target_seconds'] = count / FPS
        # The shared generator's legacy +1.5s recommendation is not this policy.
        item['recommended_min_scene_seconds'] = count / FPS
    story['durationSeconds'] = cursor / FPS
    story_bytes = (json.dumps(story, indent=2, ensure_ascii=False) + '\n').encode()
    manifest['generation_source_sha256'] = manifest.get('generation_source_sha256', manifest['source_sha256'])
    manifest['source_sha256'] = hashlib.sha256(story_bytes).hexdigest()
    manifest['timeline_fps'] = FPS
    manifest['final_hold_seconds'] = FINAL_HOLD_SECONDS
    manifest['timing_policy'] = 'Ceil measured audio to one frame; no extra interscene hold; final scene adds 0.5s.'
    validate(story, manifest, True, source_digest=manifest['source_sha256'])
    manifest['transition_gaps'] = transition_gaps(story, manifest)
    return story, manifest, story_bytes


def captions(story, manifest):
    def stamp(seconds):
        milliseconds = round(seconds * 1000)
        hours, milliseconds = divmod(milliseconds, 3600000)
        minutes, milliseconds = divmod(milliseconds, 60000)
        seconds, milliseconds = divmod(milliseconds, 1000)
        return f'{hours:02}:{minutes:02}:{seconds:02},{milliseconds:03}'
    blocks = []
    by_number = {item['number']: item for item in manifest['scenes']}
    for scene in story['scenes']:
        for cue in by_number[scene['number']]['cues']:
            begin = scene['startSeconds'] + cue['start_sample'] / SAMPLE_RATE
            end = scene['startSeconds'] + cue['end_sample'] / SAMPLE_RATE
            blocks.append(f'{len(blocks)+1}\n{stamp(begin)} --> {stamp(end)}\n{cue["text"]}\n')
    return '\n'.join(blocks)


def source_hashes():
    files = [*sorted((HERE / 'src').rglob('*')), *sorted((HERE / 'data').rglob('*')),
             HERE / 'package.json', HERE / 'package-lock.json', HERE / 'tsconfig.json',
             *sorted(HERE.glob('*.py')), *sorted((HERE / 'tests').glob('*.py'))]
    return {str(path.relative_to(HERE)): digest(path) for path in files if path.is_file()}


def render(story, manifest, output, styles):
    output = output.resolve()
    if output.is_relative_to((HERE / 'public').resolve()):
        raise ValueError('Medium render outputs must not overwrite public source assets')
    output.mkdir(parents=True, exist_ok=True)
    props = output / 'props.local.json'
    props.write_text(json.dumps({'narrationEnabled': True, 'mediaEnabled': True, 'motion': True}) + '\n')
    hashes = source_hashes()
    media = {item['path']: digest(media_path(HERE / 'public', item['path'])) for item in manifest['scenes']}
    media.update({scene['clip']['src']: digest(media_path(HERE / 'public', scene['clip']['src'])) for scene in story['scenes']})
    props_hash = digest(props)
    narration = output / 'medium-narration.sample-exact.wav'
    assembly = assemble_narration(story, manifest, HERE / 'public', narration, replace=True)
    receipt = {'props_sha256': props_hash, 'source_sha256': hashes, 'media_sha256': media,
               'duration_seconds': story['durationSeconds'], 'fps': FPS,
               'voice': manifest['voice'], 'speed': manifest['speed'],
               'transition_gaps': transition_gaps(story, manifest), 'audio_assembly': assembly, 'renders': []}
    for style in styles:
        if style not in STYLES:
            raise ValueError('Only the independent medium compositions may be rendered')
        if digest(props) != props_hash or source_hashes() != hashes:
            raise ValueError('Render inputs changed')
        video = output / f'{style}.mp4'
        original = output / f'{style}.remotion.mp4'
        command = ['npx', 'remotion', 'render', 'src/index.tsx', style, str(original),
                   '--props=' + str(props), '--concurrency=2', '--scale=1',
                   '--offthreadvideo-cache-size-in-bytes=134217728', '--offthreadvideo-threads=1',
                   '--timeout=120000', '--crf=23', '--x264-preset=fast', '--audio-bitrate=128k']
        with (output / f'{style}.log').open('w') as log:
            subprocess.run(command, cwd=HERE, stdout=log, stderr=subprocess.STDOUT, check=True)
        if digest(narration) != assembly['sha256']:
            raise ValueError('Assembled sample-exact narration changed before remux')
        provenance = {'input_sha256': digest(original), 'source_sha256': hashes, 'media_sha256': media,
                      'props_sha256': props_hash, 'binding': 'Original render generated from these checked inputs in the current render operation.'}
        remux = remux_video(original, narration, video, story['durationSeconds'], provenance,
                            public=HERE / 'public', replace=True)
        if digest(props) != props_hash or source_hashes() != hashes or any(
                digest(media_path(HERE / 'public', name)) != checksum for name, checksum in media.items()):
            raise ValueError('Inputs changed while rendering')
        receipt['renders'].append({'style': style, 'filename': video.name, 'sha256': digest(video),
                                   'bytes': video.stat().st_size, 'command': command,
                                   'original_render': {'filename': original.name, 'sha256': remux['input_sha256'],
                                                       'bytes': original.stat().st_size},
                                   'remux': remux})
        (output / 'render-manifest.local.json').write_text(json.dumps(receipt, indent=2) + '\n')
        print(f'Rendered {style}', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['prepare', 'validate', 'render'])
    parser.add_argument('--manifest', type=Path, default=HERE / 'medium-narration.local.json')
    parser.add_argument('--media', action='store_true')
    parser.add_argument('--output', type=Path, default=HERE / '../../workdir/presentation/medium-final')
    parser.add_argument('--styles', nargs='+', choices=STYLES, default=list(STYLES))
    args = parser.parse_args()
    story = read(STORY)
    if args.command == 'prepare':
        story, manifest, story_bytes = prepare_candidate(story, read(args.manifest))
        outputs = {STORY: story_bytes, CUES: (json.dumps(manifest, indent=2) + '\n').encode(),
                   HERE / 'data/medium-narration.srt': captions(story, manifest).encode()}
        # Every candidate was validated before the first canonical file is replaced.
        for path, data in outputs.items():
            path.with_suffix(path.suffix + '.tmp').write_bytes(data)
        for path in outputs:
            path.with_suffix(path.suffix + '.tmp').replace(path)
    manifest = read(CUES)
    validate(story, manifest, args.media or args.command == 'render')
    gaps = transition_gaps(story, manifest)
    print(f'Validated {len(story["scenes"])} medium scenes / {story["durationSeconds"]:.3f} seconds; '
          f'cue gaps {min(g["gap_seconds"] for g in gaps):.3f}–{max(g["gap_seconds"] for g in gaps):.3f}s', flush=True)
    if args.command == 'render':
        render(story, manifest, args.output, args.styles)


if __name__ == '__main__':
    main()
