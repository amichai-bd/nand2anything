#!/usr/bin/env python3
"""Validate encoded medium-film narration, exact section gaps, and review frames."""
from __future__ import annotations

import argparse
from fractions import Fraction
import json
import math
import subprocess
import wave
from pathlib import Path

import numpy as np

from medium_video import CUES, FPS, HERE, SAMPLE_RATE, STORY, digest, read, transition_gaps, validate
from presentation import media_path
from qa_render import correlation


def validate_probe(probe, expected_duration):
    videos = [stream for stream in probe.get('streams', []) if stream.get('codec_type') == 'video']
    audios = [stream for stream in probe.get('streams', []) if stream.get('codec_type') == 'audio']
    if len(videos) != 1 or len(audios) != 1:
        raise ValueError('Expected one encoded video and one narrator audio stream')
    video, audio = videos[0], audios[0]
    duration = float(probe['format']['duration'])
    if not math.isfinite(duration) or abs(duration - expected_duration) > 0.15:
        raise ValueError('Wrong medium-film duration')
    if video['codec_name'] != 'h264' or audio['codec_name'] != 'aac':
        raise ValueError('Expected H.264/AAC delivery')
    if (video['width'], video['height']) != (1920, 1080):
        raise ValueError('Medium films must be full-HD 1920×1080')
    if Fraction(video['avg_frame_rate']) != FPS:
        raise ValueError('Medium films must be encoded at exactly 30 fps')
    if 'nb_frames' in video and int(video['nb_frames']) != round(expected_duration * FPS):
        raise ValueError('Encoded frame count differs from the medium timeline')
    return duration, video, audio


def inspect(video_path, output):
    story = read(STORY)
    manifest = read(CUES)
    validate(story, manifest, True)
    output.mkdir(parents=True, exist_ok=True)
    probe = json.loads(subprocess.check_output([
        'ffprobe', '-v', 'error', '-show_streams', '-show_format', '-of', 'json', str(video_path)], text=True))
    duration, video, audio = validate_probe(probe, story['durationSeconds'])
    raw = subprocess.check_output([
        'ffmpeg', '-v', 'error', '-i', str(video_path), '-vn', '-ac', '1', '-ar', str(SAMPLE_RATE), '-f', 'f32le', '-'])
    decoded = np.frombuffer(raw, dtype='<f4')
    if not np.isfinite(decoded).all():
        raise ValueError('Decoded medium narration contains nonfinite samples')
    by_number = {item['number']: item for item in manifest['scenes']}
    rows = []
    extracted = []
    for scene in story['scenes']:
        item = by_number[scene['number']]
        with wave.open(str(media_path(HERE / 'public', item['path'])), 'rb') as wav:
            expected = np.frombuffer(wav.readframes(wav.getnframes()), dtype='<i2').astype(np.float32) / 32768
        begin = round(scene['startSeconds'] * SAMPLE_RATE)
        candidates = []
        # At 30 fps each boundary is exactly 800 samples; allow only resampler rounding.
        for shift in range(-2, 3):
            start = begin + shift
            actual = decoded[start:start + len(expected)]
            if start >= 0 and len(actual) == len(expected):
                candidates.append((correlation(expected, actual), shift, actual))
        if not candidates:
            raise ValueError(f'Missing medium narration tail for scene {scene["number"]}')
        score, shift, actual = max(candidates, key=lambda result: result[0])
        ratio = float(np.linalg.norm(actual) / np.linalg.norm(expected))
        if score < 0.97 or not 0.8 < ratio < 1.2:
            raise ValueError(f'Missing, shifted or changed medium narration for scene {scene["number"]}: {score}')
        cues = []
        for cue in item['cues']:
            lo, hi = cue['start_sample'], cue['end_sample']
            cue_score = correlation(expected[lo:hi], actual[lo:hi])
            if cue_score < 0.97:
                raise ValueError(f'Medium sentence cue audio mismatch: {cue["id"]}')
            cues.append({'id': cue['id'], 'correlation': cue_score,
                         'global_start_seconds': scene['startSeconds'] + lo / SAMPLE_RATE,
                         'global_end_seconds': scene['startSeconds'] + hi / SAMPLE_RATE})
        rows.append({'scene': scene['number'], 'key': scene['key'], 'correlation': score,
                     'amplitude_ratio': ratio, 'alignment_shift_samples': shift,
                     'voice': item.get('voice', manifest['voice']), 'speed': item.get('speed', manifest['speed']),
                     'source_sha256_at_synthesis': item.get('source_sha256_at_synthesis', manifest.get('generation_source_sha256')),
                     'cues': cues})
        for label, seconds in [('start', scene['startSeconds']),
                               ('middle', scene['startSeconds'] + scene['durationSeconds'] / 2),
                               ('end', scene['startSeconds'] + scene['durationSeconds'] - 1 / FPS)]:
            name = f'scene-{scene["number"]:02d}-{label}.jpg'
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-ss', str(seconds), '-i', str(video_path),
                            '-frames:v', '1', '-q:v', '2', str(output / name)], check=True)
            extracted.append({'file': name, 'seconds': seconds})
    gaps = transition_gaps(story, manifest)
    for gap in gaps:
        lo = round(gap['previous_cue_end_seconds'] * SAMPLE_RATE)
        hi = round(gap['next_cue_start_seconds'] * SAMPLE_RATE)
        samples = decoded[lo:hi]
        if len(samples) != hi - lo:
            raise ValueError('Missing encoded transition audio')
        gap['decoded_gap_rms'] = float(np.sqrt(np.mean(samples ** 2)))
        gap['decoded_gap_peak'] = float(np.max(np.abs(samples)))
        gap['within_preferred_0_3_to_0_7_seconds'] = 0.3 - 1e-9 <= gap['gap_seconds'] <= 0.7 + 1e-9
    word_count = sum(len(scene['narration'].split()) for scene in story['scenes'])
    total_audio_seconds = sum(item['duration_seconds'] for item in manifest['scenes'])
    report = {'filename': video_path.name, 'sha256': digest(video_path), 'bytes': video_path.stat().st_size,
              'duration_seconds': duration, 'width': video['width'], 'height': video['height'],
              'fps': str(Fraction(video['avg_frame_rate'])), 'video_codec': video['codec_name'],
              'audio_codec': audio['codec_name'], 'voice': manifest['voice'], 'speed': manifest['speed'],
              'script_word_count': word_count, 'narration_audio_seconds': total_audio_seconds,
              'script_words_per_audio_minute': word_count / total_audio_seconds * 60,
              'scenes': rows, 'transition_gaps': gaps, 'extracted_frames': extracted,
              'minimum_scene_correlation': min(row['correlation'] for row in rows),
              'minimum_cue_correlation': min(cue['correlation'] for row in rows for cue in row['cues']),
              'limitations': 'Signal integrity and extracted encoded frames, not subjective listening or visual approval. '
                             'Cue-to-cue gaps are measured synthesized-sentence boundaries, not phoneme-level silence. '
                             'Word rate includes pauses and uses written words, not expanded TTS tokens.'}
    (output / 'qa.json').write_text(json.dumps(report, indent=2) + '\n')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('video', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    report = inspect(args.video, args.output)
    print(json.dumps({'duration': report['duration_seconds'], 'scenes': len(report['scenes']),
                      'cues': sum(len(row['cues']) for row in report['scenes']),
                      'minimum_correlation': report['minimum_cue_correlation'],
                      'transition_gap_seconds': [gap['gap_seconds'] for gap in report['transition_gaps']]}))


if __name__ == '__main__':
    main()
