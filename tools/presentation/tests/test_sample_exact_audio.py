import copy
import importlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import sample_exact_audio


class SampleExactAudioTests(unittest.TestCase):
    def write_wav(self, path, samples):
        path.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(path), 'wb') as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(24000)
            audio.writeframes(samples)

    def fixture(self, root):
        public = root / 'package/public'
        source = public / 'voice-medium/scene-01.wav'
        samples = b'\x12\x34' * 12000
        self.write_wav(source, samples)
        story = {'durationSeconds': 2, 'scenes': [{'number': 1, 'startSeconds': 1 / 30, 'durationSeconds': 1}]}
        manifest = {'sample_rate': 24000, 'scenes': [{'number': 1, 'path': 'voice-medium/scene-01.wav',
                     'duration_seconds': 0.5, 'sha256': sample_exact_audio.digest(source)}]}
        return story, manifest, public, samples

    def test_frame_placement_is_exact_and_unused_samples_are_zero(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            story, manifest, public, samples = self.fixture(root)
            output = root / 'assembled.wav'
            receipt = sample_exact_audio.assemble_narration(story, manifest, public, output)
            with wave.open(str(output), 'rb') as audio:
                actual = audio.readframes(audio.getnframes())
                self.assertEqual(audio.getnframes(), 48000)
            self.assertEqual(actual[:1600], b'\0' * 1600)
            self.assertEqual(actual[1600:25600], samples)
            self.assertEqual(actual[25600:], b'\0' * (96000 - 25600))
            self.assertEqual(receipt['scenes'][0]['start_sample'], 800)
            self.assertEqual(receipt['samples'], 48000)

    def test_overlap_and_changed_hash_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            story, manifest, public, _ = self.fixture(root)
            scene = copy.deepcopy(story['scenes'][0]); scene['number'] = 2
            item = copy.deepcopy(manifest['scenes'][0]); item['number'] = 2
            story['scenes'].append(scene); manifest['scenes'].append(item)
            with self.assertRaisesRegex(ValueError, 'overlaps'):
                sample_exact_audio.assemble_narration(story, manifest, public, root / 'overlap.wav')
            story['scenes'].pop(); manifest['scenes'].pop()
            manifest['scenes'][0]['sha256'] = 'changed'
            with self.assertRaisesRegex(ValueError, 'hash changed'):
                sample_exact_audio.assemble_narration(story, manifest, public, root / 'changed.wav')

    def test_old_voice_outputs_are_protected_and_existing_output_requires_replace(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            story, manifest, public, _ = self.fixture(root)
            for name in ['voice-short/scene-01.wav', 'voice-synced/scene-01.wav', 'voice-medium/scene-01.wav']:
                with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'public source assets'):
                    sample_exact_audio.assemble_narration(story, manifest, public, public / name, replace=True)
            output = root / 'existing.wav'; output.write_bytes(b'untouched')
            with self.assertRaisesRegex(ValueError, 'already exists'):
                sample_exact_audio.assemble_narration(story, manifest, public, output)
            self.assertEqual(output.read_bytes(), b'untouched')

    def test_unaligned_placement_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'exact 30 fps'):
            sample_exact_audio.sample_offset(0.001)
        self.assertEqual(sample_exact_audio.sample_offset(563 / 30), 563 * 800)

    def test_remux_copies_video_and_maps_only_assembled_audio(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video, audio, output = root / 'raw.mp4', root / 'audio.wav', root / 'final.mp4'
            video.write_bytes(b'original-video'); audio.write_bytes(b'assembled-audio')
            provenance = {'input_sha256': sample_exact_audio.digest(video), 'source_sha256': {'source': 'hash'}, 'media_sha256': {'voice': 'hash'}}
            commands = []
            def run(command, check):
                self.assertTrue(check); commands.append(command)
                Path(command[-1]).write_bytes(b'remuxed-output')
            probe = json.dumps({'format': {'duration': '2'}, 'streams': [{'codec_type': 'audio', 'codec_name': 'aac', 'sample_rate': '48000'}]})
            with patch.object(sample_exact_audio, 'video_stream_hash', side_effect=['video-hash', 'video-hash']), patch.object(sample_exact_audio.subprocess, 'run', side_effect=run), patch.object(sample_exact_audio.subprocess, 'check_output', return_value=probe):
                receipt = sample_exact_audio.remux_video(video, audio, output, 2, provenance)
            command = commands[0]
            self.assertEqual(command[command.index('-c:v') + 1], 'copy')
            self.assertEqual([command[index + 1] for index, value in enumerate(command) if value == '-map'], ['0:v:0', '1:a:0'])
            self.assertEqual(command[command.index('-ar') + 1], '48000')
            self.assertEqual(video.read_bytes(), b'original-video')
            self.assertEqual(output.read_bytes(), b'remuxed-output')
            self.assertTrue(receipt['video_stream_unchanged'])
            self.assertEqual(receipt['input_sha256'], provenance['input_sha256'])

    def test_remux_rejects_wrong_provenance_or_public_output_before_ffmpeg(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); video = root / 'raw.mp4'; video.write_bytes(b'video')
            with patch.object(sample_exact_audio.subprocess, 'run') as run:
                with self.assertRaisesRegex(ValueError, 'provenance binding'):
                    sample_exact_audio.remux_video(video, root / 'audio.wav', root / 'out.mp4', 2, {})
                with self.assertRaisesRegex(ValueError, 'public source assets'):
                    sample_exact_audio.remux_video(video, root / 'audio.wav', root / 'public/voice-short/out.mp4', 2, {}, public=root / 'public')
                run.assert_not_called()

    def test_cli_rejects_all_path_aliases_before_assembly(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); package = root / 'package'; package.mkdir()
            video = root / 'input.mp4'; video.write_bytes(b'preserve input')
            output = root / 'final.mp4'; render_receipt = root / 'render.local.json'
            for extra in [['--wav', str(video)], ['--wav', str(output)], ['--output', str(video)],
                          ['--wav', str(output.with_suffix('.audio-repair.local.json'))],
                          ['--output', str(render_receipt)], ['--wav', str(video), '--replace']]:
                argv = ['sample_exact_audio.py', str(video), '--output', str(output),
                        '--package', str(package), '--render-receipt', str(render_receipt), *extra]
                with self.subTest(extra=extra), patch.object(sys, 'argv', argv), patch.object(sample_exact_audio, 'assemble_narration') as assemble:
                    with self.assertRaisesRegex(ValueError, 'collide'):
                        sample_exact_audio.main()
                    assemble.assert_not_called()
                self.assertEqual(video.read_bytes(), b'preserve input')

    def test_cli_rejects_source_outputs_existing_outputs_and_symlink_aliases(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); package = root / 'package'; package.mkdir()
            video = root / 'input.mp4'; video.write_bytes(b'preserve input')
            receipt = root / 'render.local.json'; output = root / 'final.mp4'
            for name in ['public/voice-short/output.wav', 'public/voice-synced/output.wav', 'data/medium-narration.json', 'data/medium-story.json']:
                with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'collide|source package'):
                    sample_exact_audio.preflight_paths(video, output, package / name, root / 'repair.json', package, receipt, replace=True)
            output.write_bytes(b'preserve output')
            with self.assertRaisesRegex(ValueError, 'already exists'):
                sample_exact_audio.preflight_paths(video, output, root / 'audio.wav', root / 'repair.json', package, receipt)
            alias = root / 'alias.mp4'; alias.symlink_to(video)
            with self.assertRaisesRegex(ValueError, 'collide'):
                sample_exact_audio.preflight_paths(video, alias, root / 'audio.wav', root / 'repair.json', package, receipt, replace=True)
            self.assertEqual(video.read_bytes(), b'preserve input')
            self.assertEqual(output.read_bytes(), b'preserve output')

    def receipt_fixture(self, root):
        package = root / 'package'; (package / 'data').mkdir(parents=True); (package / 'src').mkdir()
        (package / 'src/index.tsx').write_text('visual source')
        (package / 'package-lock.json').write_text('{}')
        story = {'durationSeconds': 2, 'scenes': [{'clip': {'src': 'footage.mp4'}}]}
        manifest = {'scenes': [{'path': 'voice.wav'}]}
        (package / 'data/medium-story.json').write_text(json.dumps(story))
        (package / 'data/medium-narration.json').write_text(json.dumps(manifest))
        public = package / 'public'; public.mkdir()
        (public / 'footage.mp4').write_bytes(b'footage'); (public / 'voice.wav').write_bytes(b'voice')
        video = root / 'Original.mp4'; video.write_bytes(b'original video')
        props = root / 'props.local.json'; props.write_text('{}')
        receipt = {'source_sha256': sample_exact_audio.visual_source_hashes(package),
                   'media_sha256': {name: sample_exact_audio.digest(public / name) for name in ['footage.mp4', 'voice.wav']},
                   'props_sha256': sample_exact_audio.digest(props), 'duration_seconds': 2, 'fps': 30,
                   'renders': [{'filename': video.name, 'sha256': sample_exact_audio.digest(video)}]}
        receipt_path = root / 'render-manifest.local.json'; receipt_path.write_text(json.dumps(receipt))
        return package, video, receipt_path, receipt

    def test_renderer_remuxes_before_recording_final_hash_and_keeps_original_receipt(self):
        import medium_video
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); source = root / 'verified-source.bin'; source.write_bytes(b'media')
            output = root / 'delivery'; order = []
            story = {'durationSeconds': 2, 'scenes': [{'clip': {'src': 'footage.mp4'}}]}
            manifest = {'voice': 'am_michael', 'speed': 1.35, 'scenes': [{'path': 'voice-medium/a.wav'}]}
            def assemble(story, manifest, public, path, replace):
                path.write_bytes(b'exact narration')
                return {'sha256': medium_video.digest(path), 'samples': 48000}
            def render(command, **kwargs):
                order.append('render')
                Path(command[5]).write_bytes(b'original rendered video')
            def remux(original, narration, final, duration, provenance, **kwargs):
                order.append('remux')
                self.assertEqual(provenance['input_sha256'], medium_video.digest(original))
                final.write_bytes(b'sample-exact final')
                return {'input_sha256': medium_video.digest(original), 'video_stream_sha256': 'unchanged', 'video_stream_unchanged': True}
            with patch.object(medium_video, 'source_hashes', return_value={'src/test': 'source hash'}), patch.object(medium_video, 'media_path', return_value=source), patch.object(medium_video, 'transition_gaps', return_value=[]), patch.object(medium_video, 'assemble_narration', side_effect=assemble), patch.object(medium_video.subprocess, 'run', side_effect=render), patch.object(medium_video, 'remux_video', side_effect=remux):
                medium_video.render(story, manifest, output, ['MediumFactory'])
            receipt = json.loads((output / 'render-manifest.local.json').read_text())
            row = receipt['renders'][0]
            self.assertEqual(order, ['render', 'remux'])
            self.assertEqual(row['sha256'], medium_video.digest(output / 'MediumFactory.mp4'))
            self.assertEqual(row['original_render']['filename'], 'MediumFactory.remotion.mp4')
            self.assertEqual(row['original_render']['sha256'], medium_video.digest(output / 'MediumFactory.remotion.mp4'))
            self.assertEqual(row['remux']['video_stream_sha256'], 'unchanged')
            self.assertEqual(receipt['audio_assembly']['samples'], 48000)

    def test_receipt_binds_current_sources_media_props_and_exact_movie(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); package, video, path, _ = self.receipt_fixture(root)
            binding = sample_exact_audio.verify_render_receipt(video, path, package)
            self.assertEqual(binding['input_sha256'], sample_exact_audio.digest(video))
            (package / 'maintenance.py').write_text('changed maintenance implementation')
            sample_exact_audio.verify_render_receipt(video, path, package)
            (package / 'src/index.tsx').write_text('changed visuals')
            with self.assertRaisesRegex(ValueError, 'visual/story/configuration'):
                sample_exact_audio.verify_render_receipt(video, path, package)

    def test_receipt_rejects_changed_movie_media_props_and_incomplete_media_set(self):
        for change, message in [('movie', 'filename and SHA-256'), ('media', 'source media'), ('props', 'props differ'), ('missing', 'complete current medium media')]:
            with self.subTest(change=change), tempfile.TemporaryDirectory() as directory:
                root = Path(directory); package, video, path, receipt = self.receipt_fixture(root)
                if change == 'movie': video.write_bytes(b'changed movie')
                elif change == 'media': (package / 'public/voice.wav').write_bytes(b'changed voice')
                elif change == 'props': (root / 'props.local.json').write_text('{"changed":true}')
                else:
                    receipt['media_sha256'].pop('voice.wav'); path.write_text(json.dumps(receipt))
                with self.assertRaisesRegex(ValueError, message):
                    sample_exact_audio.verify_render_receipt(video, path, package)


if __name__ == '__main__':
    unittest.main()
