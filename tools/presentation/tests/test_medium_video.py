import copy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import medium_video


class MediumVideoTests(unittest.TestCase):
    def fixture(self, samples=484800):
        story = {'durationSeconds': 189, 'voice': {'id': 'am_michael', 'speed': 1.35}, 'scenes': []}
        manifest = {'voice': 'am_michael', 'speed': 1.35, 'sample_rate': 24000,
                    'source_sha256': 'generation-digest', 'scenes': []}
        for number in range(1, 10):
            text = f'Measured scene {number}.'
            story['scenes'].append({'number': number, 'key': f'scene-{number}', 'startSeconds': (number - 1) * 21,
                                    'durationSeconds': 21, 'narration': text, 'beats': ['One sentence'],
                                    'clip': {'src': 'tetris/project-demo.mp4', 'trimBeforeSeconds': 0, 'durationSeconds': 21}})
            manifest['scenes'].append({'number': number, 'path': f'voice-medium/scene-{number:02}.wav',
                                       'duration_seconds': round(samples / 24000, 6), 'sha256': 'fake-audio-hash',
                                       'target_seconds': 21, 'recommended_min_scene_seconds': 23,
                                       'cues': [{'id': f'scene-{number:02}-sentence-01', 'text': text,
                                                 'start_sample': 6000, 'end_sample': samples - 8400,
                                                 'start_seconds': 0.25, 'end_seconds': round((samples - 8400) / 24000, 6)}]})
        return story, manifest

    def candidate(self, samples=484800):
        story, manifest = self.fixture(samples)
        with patch.object(medium_video, 'validate'):
            return medium_video.prepare_candidate(story, manifest)

    def validate(self, story, manifest):
        return medium_video.validate(story, manifest, source_digest=manifest['source_sha256'])

    def test_medium_story_is_separate_and_uses_actual_project_assets(self):
        story = medium_video.read(medium_video.STORY)
        self.assertEqual([scene['key'] for scene in story['scenes']],
                         ['hook', 'factory', 'tetris', 'mario', 'doom', 'linux', 'complexity', 'workflow', 'closing'])
        self.assertEqual(story['voice']['id'], 'am_michael')
        self.assertLess(story['voice']['speed'], 1.5)
        self.assertEqual(story['scenes'][2]['clip']['src'], 'tetris/project-demo.mp4')
        self.assertNotEqual(medium_video.STORY.name, 'short-story.json')
        self.assertNotEqual(medium_video.CUES.name, 'narration-cues.json')

    def test_adopted_cues_bind_story_and_voice_when_available(self):
        if not medium_video.CUES.exists():
            self.skipTest('Medium narration generation not yet adopted')
        story = medium_video.read(medium_video.STORY)
        manifest = medium_video.read(medium_video.CUES)
        if not manifest['scenes']:
            self.skipTest('Medium narration generation not yet adopted')
        medium_video.validate(story, manifest)

    def test_prepare_uses_frame_ceiling_without_legacy_pause(self):
        story, manifest = self.fixture()
        original_story, original_manifest = copy.deepcopy(story), copy.deepcopy(manifest)
        with patch.object(medium_video, 'validate') as validate:
            candidate, measured, encoded = medium_video.prepare_candidate(story, manifest)
        self.assertEqual(candidate['durationSeconds'], 182.3)
        self.assertEqual(candidate['scenes'][0]['durationSeconds'], 20.2)
        self.assertEqual(candidate['scenes'][-1]['durationSeconds'], 20.7)
        self.assertEqual(candidate['scenes'][1]['startSeconds'], 20.2)
        self.assertEqual(validate.call_args.args[0], candidate)
        self.assertTrue(validate.call_args.args[2])
        self.assertEqual(measured['source_sha256'], hashlib.sha256(encoded).hexdigest())
        self.assertEqual(json.loads(encoded), candidate)
        self.assertEqual(measured['generation_source_sha256'], 'generation-digest')
        self.assertEqual(measured['scenes'][0]['recommended_min_scene_seconds'], 20.2)
        self.assertEqual(story, original_story)
        self.assertEqual(manifest, original_manifest)
        self.assertEqual(self.validate(candidate, measured), 9)

    def test_rounded_sample_duration_does_not_add_spurious_frame(self):
        story, manifest, _ = self.candidate(samples=486400)
        self.assertEqual(medium_video.frames(story['scenes'][0]['durationSeconds']), 608)
        self.assertEqual(manifest['scenes'][0]['duration_seconds'], 486400 / 24000)
        self.assertEqual(self.validate(story, manifest), 9)

    def test_non_frame_audio_ceil_adds_less_than_one_frame(self):
        story, manifest, _ = self.candidate(samples=484801)
        self.assertEqual(medium_video.frames(story['scenes'][0]['durationSeconds']), 607)
        gaps = medium_video.transition_gaps(story, manifest)
        self.assertTrue(all(0.6 < gap['gap_seconds'] < 0.634 for gap in gaps))
        self.assertEqual(self.validate(story, manifest), 9)

    def test_section_gaps_use_last_and_first_measured_cues(self):
        story, manifest, _ = self.candidate()
        gaps = medium_video.transition_gaps(story, manifest)
        self.assertEqual(len(gaps), 8)
        self.assertAlmostEqual(gaps[0]['previous_cue_end_seconds'], 19.85)
        self.assertAlmostEqual(gaps[0]['next_cue_start_seconds'], 20.45)
        self.assertTrue(all(abs(gap['gap_seconds'] - 0.6) < 1e-9 for gap in gaps))

    def test_rejects_long_section_pause(self):
        story, manifest, _ = self.candidate()
        story['scenes'][0]['durationSeconds'] += 0.5
        story['scenes'][0]['clip']['durationSeconds'] += 0.5
        manifest['scenes'][0]['target_seconds'] += 0.5
        for scene in story['scenes'][1:]:
            scene['startSeconds'] += 0.5
        story['durationSeconds'] += 0.5
        with self.assertRaisesRegex(ValueError, 'cue-to-cue gap'):
            self.validate(story, manifest)

    def test_rejects_short_section_pause(self):
        story, manifest, _ = self.candidate()
        cue = manifest['scenes'][0]['cues'][-1]
        cue['end_sample'] = 484800
        cue['end_seconds'] = 20.2
        with self.assertRaisesRegex(ValueError, 'cue-to-cue gap'):
            self.validate(story, manifest)

    def test_rejects_invalid_duration_range(self):
        for duration in [179.9, 240.1, float('nan'), True]:
            with self.subTest(duration=duration):
                story, manifest, _ = self.candidate()
                story['durationSeconds'] = duration
                with self.assertRaisesRegex(ValueError, '3–4 minutes'):
                    self.validate(story, manifest)

    def test_rejects_unaligned_scene_start_or_duration(self):
        for field in ['startSeconds', 'durationSeconds']:
            with self.subTest(field=field):
                story, manifest, _ = self.candidate()
                story['scenes'][1][field] += 0.001
                with self.assertRaisesRegex(ValueError, 'aligned'):
                    self.validate(story, manifest)

    def test_rejects_gaps_or_overlaps(self):
        story, manifest, _ = self.candidate()
        story['scenes'][1]['startSeconds'] += 1 / 30
        with self.assertRaisesRegex(ValueError, 'gap or overlap'):
            self.validate(story, manifest)

    def test_rejects_wrong_voice_speed_and_source(self):
        for field, value, error in [('voice', 'af_heart', 'male'), ('speed', 1.5, 'speed'),
                                    ('source_sha256', 'stale', 'Stale')]:
            with self.subTest(field=field):
                story, manifest, _ = self.candidate()
                expected_digest = manifest['source_sha256']
                manifest[field] = value
                with self.assertRaisesRegex(ValueError, error):
                    medium_video.validate(story, manifest, source_digest=expected_digest)

    def test_rejects_missing_or_duplicate_manifest_scene(self):
        for duplicate in [False, True]:
            story, manifest = self.fixture()
            manifest['scenes'].pop()
            if duplicate:
                manifest['scenes'].append(copy.deepcopy(manifest['scenes'][0]))
            with self.assertRaisesRegex(ValueError, 'every medium scene exactly once'):
                medium_video.prepare_candidate(story, manifest)

    def test_rejects_beat_mismatch_or_old_voice_directory(self):
        story, manifest, _ = self.candidate()
        story['scenes'][0]['beats'].append('Unmeasured')
        with self.assertRaisesRegex(ValueError, 'exact sentence'):
            self.validate(story, manifest)
        story['scenes'][0]['beats'].pop()
        manifest['scenes'][0]['path'] = 'voice-short/scene-01.wav'
        with self.assertRaisesRegex(ValueError, 'voice-medium'):
            self.validate(story, manifest)

    def test_rejects_text_and_sample_boundary_changes(self):
        story, manifest, _ = self.candidate()
        manifest['scenes'][0]['cues'][0]['text'] = 'Wrong text.'
        with self.assertRaisesRegex(ValueError, 'canonical narration'):
            self.validate(story, manifest)
        story, manifest, _ = self.candidate()
        manifest['scenes'][0]['cues'][0]['start_sample'] += 100
        with self.assertRaisesRegex(ValueError, 'offsets disagree'):
            self.validate(story, manifest)

    def test_prepare_failure_does_not_mutate_inputs(self):
        story, manifest = self.fixture()
        original = copy.deepcopy((story, manifest))
        with patch.object(medium_video, 'validate', side_effect=ValueError('reject candidate')):
            with self.assertRaisesRegex(ValueError, 'reject candidate'):
                medium_video.prepare_candidate(story, manifest)
        self.assertEqual((story, manifest), original)

    def test_srt_uses_global_fractional_frame_and_sample_times(self):
        story, manifest, _ = self.candidate(samples=484801)
        srt = medium_video.captions(story, manifest)
        self.assertIn('00:00:00,250 --> 00:00:19,850\nMeasured scene 1.', srt)
        self.assertIn('00:00:20,483 --> 00:00:40,083\nMeasured scene 2.', srt)
        self.assertEqual(srt.count(' --> '), 9)

    def test_scene_speed_override_requires_matching_synthesis_provenance(self):
        story, manifest, _ = self.candidate()
        story['voice']['sceneSpeeds'] = {'8': 1.25}
        with self.assertRaisesRegex(ValueError, 'explicit voice, speed'):
            self.validate(story, manifest)
        for item in manifest['scenes']:
            item.update(voice='am_michael', speed=1.25 if item['number'] == 8 else 1.35,
                        source_sha256_at_synthesis='a' * 64)
        self.assertEqual(self.validate(story, manifest), 9)
        manifest['scenes'][7]['speed'] = 1.35
        with self.assertRaisesRegex(ValueError, 'speed provenance'):
            self.validate(story, manifest)

    def test_rejects_invalid_override_and_synthesis_hash(self):
        story, manifest, _ = self.candidate()
        story['voice']['sceneSpeeds'] = {'10': 1.25}
        with self.assertRaisesRegex(ValueError, 'existing medium scenes'):
            self.validate(story, manifest)
        story['voice']['sceneSpeeds'] = {}
        manifest['scenes'][0]['source_sha256_at_synthesis'] = 'unverified'
        with self.assertRaisesRegex(ValueError, 'synthesis-source hash'):
            self.validate(story, manifest)

    def test_generator_wrapper_groups_speeds_and_records_actual_provenance(self):
        import generate_medium_narration
        story, _ = self.fixture()
        story['voice'].update(pauseSeconds=0.1, sceneSpeeds={'8': 1.25})
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            story_path, manifest_path = path / 'story.json', path / 'narration.local.json'
            story_path.write_text(json.dumps(story))
            source_hash = hashlib.sha256(story_path.read_bytes()).hexdigest()
            commands = []
            def generate(command, check):
                self.assertTrue(check)
                commands.append(command)
                partial_path = Path(command[command.index('--manifest') + 1])
                speed = float(command[command.index('--speed') + 1])
                numbers = [int(number) for number in command[command.index('--scenes') + 1:]]
                partial_path.write_text(json.dumps({'source_sha256': source_hash, 'speed': speed,
                                                    'voice': 'am_michael', 'scenes': [{'number': number} for number in numbers]}))
            argv = ['generate_medium_narration.py', '--models', str(path / 'models'),
                    '--story', str(story_path), '--output', str(path / 'public/voice-medium'),
                    '--manifest', str(manifest_path)]
            with patch.object(generate_medium_narration, 'HERE', path), patch.object(sys, 'argv', argv), patch.object(generate_medium_narration.subprocess, 'run', side_effect=generate):
                generate_medium_narration.main()
            measured = medium_video.read(manifest_path)
            self.assertEqual(len(commands), 2)
            self.assertEqual(measured['speed'], 1.35)
            self.assertEqual([item['number'] for item in measured['scenes']], list(range(1, 10)))
            self.assertEqual([item['speed'] for item in measured['scenes']], [1.35] * 7 + [1.25, 1.35])
            self.assertTrue(all(item['source_sha256_at_synthesis'] == source_hash for item in measured['scenes']))
            self.assertTrue(all(item['voice'] == 'am_michael' for item in measured['scenes']))
            self.assertTrue(all('--normalize' in command for command in commands))
            self.assertTrue(all(command[command.index('--pause') + 1] == '0.1' for command in commands))

    def test_generator_wrapper_rejects_source_change_without_adopting_manifest(self):
        import generate_medium_narration
        story, _ = self.fixture()
        story['voice']['pauseSeconds'] = 0.1
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            story_path, manifest_path = path / 'story.json', path / 'narration.local.json'
            story_path.write_text(json.dumps(story))
            source_hash = hashlib.sha256(story_path.read_bytes()).hexdigest()
            def generate(command, check):
                partial_path = Path(command[command.index('--manifest') + 1])
                partial_path.write_text(json.dumps({'source_sha256': source_hash, 'scenes': []}))
                story_path.write_text(json.dumps(story) + '\n')
            argv = ['generate_medium_narration.py', '--models', str(path / 'models'),
                    '--story', str(story_path), '--manifest', str(manifest_path)]
            with patch.object(generate_medium_narration, 'HERE', path), patch.object(sys, 'argv', argv), patch.object(generate_medium_narration.subprocess, 'run', side_effect=generate):
                with self.assertRaisesRegex(ValueError, 'Story changed'):
                    generate_medium_narration.main()
            self.assertFalse(manifest_path.exists())

    def test_generator_wrapper_rejects_non_medium_audio_outputs_before_synthesis(self):
        import generate_medium_narration
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for destination in ['public/voice-short', 'public/voice-synced', 'public/voice-medium/../voice-short',
                                'public/voice-medium-other', 'outside/voice-medium']:
                with self.subTest(destination=destination):
                    argv = ['generate_medium_narration.py', '--models', str(root / 'models'),
                            '--output', str(root / destination)]
                    with patch.object(generate_medium_narration, 'HERE', root), patch.object(sys, 'argv', argv), patch.object(generate_medium_narration.subprocess, 'run') as run:
                        with self.assertRaisesRegex(ValueError, 'under public/voice-medium'):
                            generate_medium_narration.main()
                        run.assert_not_called()

    def test_generator_wrapper_rejects_canonical_manifest_before_synthesis(self):
        import generate_medium_narration
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for filename in ['story.json', 'short-story.json', 'narration-cues.json', 'short-narration.json', 'medium-narration.json']:
                with self.subTest(filename=filename):
                    argv = ['generate_medium_narration.py', '--models', str(root / 'models'),
                            '--manifest', str(root / 'data' / filename)]
                    with patch.object(generate_medium_narration, 'HERE', root), patch.object(sys, 'argv', argv), patch.object(generate_medium_narration.subprocess, 'run') as run:
                        with self.assertRaisesRegex(ValueError, 'protected canonical inputs'):
                            generate_medium_narration.main()
                        run.assert_not_called()

    def test_generator_wrapper_rejects_old_story_inputs_before_synthesis(self):
        import generate_medium_narration
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for filename in ['story.json', 'short-story.json']:
                with self.subTest(filename=filename):
                    argv = ['generate_medium_narration.py', '--models', str(root / 'models'),
                            '--story', str(root / 'data' / filename)]
                    with patch.object(generate_medium_narration, 'HERE', root), patch.object(sys, 'argv', argv), patch.object(generate_medium_narration.subprocess, 'run') as run:
                        with self.assertRaisesRegex(ValueError, 'protected canonical inputs'):
                            generate_medium_narration.main()
                        run.assert_not_called()

    def test_generator_wrapper_rejects_nonlocal_manifest_and_story_overwrite(self):
        import generate_medium_narration
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cases = [(['--manifest', str(root / 'narration.json')], '.local.json filename'),
                     (['--story', str(root / 'custom.local.json'), '--manifest', str(root / 'custom.local.json')],
                      'protected canonical inputs')]
            for options, message in cases:
                with self.subTest(options=options):
                    argv = ['generate_medium_narration.py', '--models', str(root / 'models'), *options]
                    with patch.object(generate_medium_narration, 'HERE', root), patch.object(sys, 'argv', argv), patch.object(generate_medium_narration.subprocess, 'run') as run:
                        with self.assertRaisesRegex(ValueError, message):
                            generate_medium_narration.main()
                        run.assert_not_called()

    def test_streaming_hash_and_json_reader(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'sample.json'
            path.write_text('{"value": 1}')
            self.assertEqual(medium_video.read(path), {'value': 1})
            self.assertEqual(medium_video.digest(path), hashlib.sha256(path.read_bytes()).hexdigest())


if __name__ == '__main__':
    unittest.main()
