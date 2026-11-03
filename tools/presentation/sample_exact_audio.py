#!/usr/bin/env python3
"""Assemble medium narration on its exact sample clock and copy-remux its video.

Narrator WAVs and the original render remain unchanged; delivered video packets
are verified identical after replacing only the narration track.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import wave

FPS = 30
SAMPLE_RATE = 24000
SAMPLES_PER_FRAME = SAMPLE_RATE // FPS


def digest(path):
    checksum = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            checksum.update(block)
    return checksum.hexdigest()


def sample_offset(seconds):
    if not isinstance(seconds, (int, float)) or isinstance(seconds, bool) or not math.isfinite(seconds) or seconds < 0:
        raise ValueError('Timeline seconds must be finite and nonnegative')
    frames = round(seconds * FPS)
    if abs(frames - seconds * FPS) > 0.000001:
        raise ValueError('Narration placement must align to an exact 30 fps frame')
    return frames * SAMPLES_PER_FRAME


def assemble_narration(story, manifest, public, output, replace=False):
    public = Path(public).resolve()
    output = Path(output).resolve()
    if output.is_relative_to(public):
        raise ValueError('Assembled narration must not overwrite public source assets')
    if output.exists() and not replace:
        raise ValueError('Assembled WAV already exists; replacement requires explicit approval')
    if manifest.get('sample_rate') != SAMPLE_RATE:
        raise ValueError('Expected a 24000 Hz narration manifest')
    total_samples = sample_offset(story['durationSeconds'])
    timeline = bytearray(total_samples * 2)
    scenes = manifest['scenes']
    by_number = {item['number']: item for item in scenes}
    if len(scenes) != len(story['scenes']) or len(by_number) != len(scenes) or set(by_number) != {scene['number'] for scene in story['scenes']}:
        raise ValueError('Narration manifest must cover each scene exactly once')
    previous_end = 0
    sources = []
    for scene in story['scenes']:
        item = by_number[scene['number']]
        relative = Path(item['path'])
        if relative.is_absolute() or '..' in relative.parts:
            raise ValueError('Narration path must remain beneath public/')
        path = (public / relative).resolve()
        if not path.is_relative_to(public):
            raise ValueError('Narration path escapes public/')
        if digest(path) != item['sha256']:
            raise ValueError(f'Narration audio hash changed for scene {scene["number"]}')
        with wave.open(str(path), 'rb') as audio:
            if (audio.getframerate(), audio.getnchannels(), audio.getsampwidth(), audio.getcomptype()) != (SAMPLE_RATE, 1, 2, 'NONE'):
                raise ValueError('Expected uncompressed 24000 Hz mono PCM16 narration')
            count = audio.getnframes()
            if count != round(item['duration_seconds'] * SAMPLE_RATE):
                raise ValueError('Narration duration does not match verified WAV samples')
            samples = audio.readframes(count)
            if len(samples) != count * 2:
                raise ValueError('Narration WAV is truncated')
        start = sample_offset(scene['startSeconds'])
        end = start + count
        scene_end = start + sample_offset(scene['durationSeconds'])
        if start < previous_end or end > scene_end or end > total_samples:
            raise ValueError('Narration overlaps another scene or exceeds the timeline')
        timeline[start * 2:end * 2] = samples
        previous_end = end
        sources.append({'scene': scene['number'], 'path': item['path'], 'sha256': item['sha256'],
                        'start_sample': start, 'samples': count, 'end_sample': end})
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=output.parent, prefix=output.stem + '-', suffix='.assembling.wav', delete=False) as staging:
        temporary = Path(staging.name)
    with wave.open(str(temporary), 'wb') as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(SAMPLE_RATE)
        audio.writeframes(timeline)
    temporary.replace(output)
    return {'filename': output.name, 'sha256': digest(output), 'sample_rate': SAMPLE_RATE,
            'samples': total_samples, 'duration_seconds': total_samples / SAMPLE_RATE, 'scenes': sources}


def video_stream_hash(path):
    result = subprocess.check_output([
        'ffmpeg', '-nostdin', '-v', 'error', '-i', str(path), '-map', '0:v:0',
        '-c:v', 'copy', '-f', 'hash', '-hash', 'sha256', '-'], text=True).strip()
    if not result.startswith('SHA256='):
        raise ValueError('Could not obtain compressed video-stream SHA-256')
    return result.split('=', 1)[1]


def remux_video(video, narration, output, duration_seconds, provenance, public=None, replace=False):
    video, narration, output = (Path(path).resolve() for path in (video, narration, output))
    if output in (video, narration):
        raise ValueError('Sample-exact remux must use a separate output file')
    if public is not None and output.is_relative_to(Path(public).resolve()):
        raise ValueError('Remux output must not overwrite public source assets')
    if output.exists() and not replace:
        raise ValueError('Remux output already exists; replacement requires explicit approval')
    if not isinstance(duration_seconds, (int, float)) or not math.isfinite(duration_seconds) or duration_seconds <= 0:
        raise ValueError('Remux duration must be finite and positive')
    source_hash = digest(video)
    if not isinstance(provenance, dict) or provenance.get('input_sha256') != source_hash or not provenance.get('source_sha256') or not provenance.get('media_sha256'):
        raise ValueError('Remux requires a verified render and current-source provenance binding')
    source_stream_hash = video_stream_hash(video)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=output.parent, prefix=output.stem + '-', suffix='.muxing.mp4', delete=False) as staging:
        temporary = Path(staging.name)
    command = ['ffmpeg', '-nostdin', '-v', 'error', '-y', '-i', str(video), '-i', str(narration),
               '-map', '0:v:0', '-map', '1:a:0', '-c:v', 'copy', '-c:a', 'aac',
               '-b:a', '128k', '-ar', '48000', '-ac', '1', '-t', str(duration_seconds),
               '-movflags', '+faststart', str(temporary)]
    subprocess.run(command, check=True)
    if digest(video) != source_hash:
        raise ValueError('Original rendered video changed during remux')
    if video_stream_hash(temporary) != source_stream_hash:
        raise ValueError('Remux changed the encoded video stream')
    probe = json.loads(subprocess.check_output([
        'ffprobe', '-v', 'error', '-show_streams', '-show_format', '-of', 'json', str(temporary)], text=True))
    if abs(float(probe['format']['duration']) - duration_seconds) > 0.001:
        raise ValueError('Remux duration differs from the exact narration timeline')
    audios = [stream for stream in probe['streams'] if stream['codec_type'] == 'audio']
    if len(audios) != 1 or audios[0]['codec_name'] != 'aac' or int(audios[0]['sample_rate']) != 48000:
        raise ValueError('Expected one 48000 Hz AAC narration stream')
    temporary.replace(output)
    return {'input_filename': video.name, 'input_sha256': source_hash, 'filename': output.name,
            'sha256': digest(output), 'bytes': output.stat().st_size,
            'video_stream_sha256': source_stream_hash, 'video_stream_unchanged': True,
            'duration_seconds': duration_seconds, 'command': command, 'provenance': provenance}


def visual_source_hashes(package):
    package = Path(package).resolve()
    files = [*sorted((package / 'src').rglob('*')), *sorted((package / 'data').rglob('*')),
             package / 'package.json', package / 'package-lock.json', package / 'tsconfig.json']
    return {str(path.relative_to(package)): digest(path) for path in files if path.is_file()}


def verify_render_receipt(video, render_receipt, package):
    """Bind an existing movie to the current visuals, story, props, and media."""
    video, render_receipt, package = (Path(path).resolve() for path in (video, render_receipt, package))
    receipt = json.loads(render_receipt.read_text())
    movie_hash = digest(video)
    candidates = [item for row in receipt.get('renders', []) for item in (row, row.get('original_render', {}))]
    if not any(item.get('filename') == video.name and item.get('sha256') == movie_hash for item in candidates):
        raise ValueError('Input movie is not bound by filename and SHA-256 to the render receipt')
    sources = visual_source_hashes(package)
    recorded = receipt.get('source_sha256', {})
    keys = {key for key in recorded if key.startswith(('src/', 'data/')) or key in ('package.json', 'package-lock.json', 'tsconfig.json')}
    if not sources or keys != set(sources) or any(recorded[key] != value for key, value in sources.items()):
        raise ValueError('Current visual/story/configuration sources differ from the render receipt')
    story = json.loads((package / 'data/medium-story.json').read_text())
    manifest = json.loads((package / 'data/medium-narration.json').read_text())
    expected_media = {scene['clip']['src'] for scene in story['scenes']} | {item['path'] for item in manifest['scenes']}
    if set(receipt.get('media_sha256', {})) != expected_media:
        raise ValueError('Render receipt does not cover the complete current medium media set')
    public = (package / 'public').resolve()
    media = {}
    for name in expected_media:
        path = (public / name).resolve()
        if not path.is_relative_to(public) or digest(path) != receipt['media_sha256'][name]:
            raise ValueError('Current source media differs from the render receipt')
        media[name] = receipt['media_sha256'][name]
    props = render_receipt.parent / 'props.local.json'
    if digest(props) != receipt.get('props_sha256'):
        raise ValueError('Render props differ from the receipt')
    if receipt.get('duration_seconds') != story['durationSeconds'] or receipt.get('fps') != FPS:
        raise ValueError('Render receipt timing differs from the current story')
    return {'input_sha256': movie_hash, 'render_receipt_sha256': digest(render_receipt),
            'render_receipt_filename': render_receipt.name, 'source_sha256': sources,
            'media_sha256': media, 'props_sha256': receipt['props_sha256'],
            'binding': 'Verified original render receipt against current visuals, story, props, and media; maintenance Python files may change.'}


def preflight_paths(video, output, wav, receipt, package, render_receipt, qa_output=None, replace=False):
    """Reject aliases and protected or pre-existing outputs before any writes."""
    video, output, wav, receipt, package, render_receipt = (
        Path(path).resolve() for path in (video, output, wav, receipt, package, render_receipt))
    derived = [output, wav, receipt]
    if qa_output is not None:
        derived.append(Path(qa_output).resolve())
    protected = {video, render_receipt, package / 'data/medium-story.json', package / 'data/medium-narration.json'}
    if len(set(derived)) != len(derived) or any(path in protected for path in derived):
        raise ValueError('Repair output paths collide with an input or with each other')
    if any(path.is_relative_to(package) for path in derived):
        raise ValueError('Repair outputs must remain outside the presentation source package, including public assets')
    if any(path.exists() for path in derived) and not replace:
        raise ValueError('Repair output already exists; use --replace only to replace your derived artifacts')
    return output, wav, receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('video', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--render-receipt', type=Path, required=True)
    parser.add_argument('--package', type=Path, default=Path.cwd())
    parser.add_argument('--wav', type=Path)
    parser.add_argument('--qa-output', type=Path)
    parser.add_argument('--replace', action='store_true', help='Replace only existing derived artifacts, never input/source files.')
    args = parser.parse_args()
    package = args.package.resolve()
    public = package / 'public'
    wav = args.wav or args.output.with_suffix('.narration.wav')
    receipt_path = args.output.with_suffix('.audio-repair.local.json')
    output, wav, receipt_path = preflight_paths(args.video, args.output, wav, receipt_path, package,
                                               args.render_receipt, args.qa_output, args.replace)
    provenance = verify_render_receipt(args.video, args.render_receipt, package)
    sys.path.insert(0, str(package))
    import medium_video
    story = medium_video.read(package / 'data/medium-story.json')
    manifest = medium_video.read(package / 'data/medium-narration.json')
    medium_video.validate(story, manifest, True)
    assembly = assemble_narration(story, manifest, public, wav, replace=args.replace)
    remux = remux_video(args.video, wav, output, story['durationSeconds'], provenance,
                        public=public, replace=args.replace)
    receipt = {'assembly': assembly, 'remux': remux,
               'reason': 'Replace Remotion millisecond-rounded audio delays with exact frame/sample placement.'}
    receipt_path.write_text(json.dumps(receipt, indent=2) + '\n')
    print(json.dumps({'video': str(output), 'duration_seconds': story['durationSeconds'],
                      'video_stream_unchanged': True, 'receipt': str(receipt_path)}), flush=True)
    if args.qa_output:
        subprocess.run([sys.executable, str(package / 'qa_medium.py'), str(output),
                        '--output', str(args.qa_output)], check=True)


if __name__ == '__main__':
    main()
