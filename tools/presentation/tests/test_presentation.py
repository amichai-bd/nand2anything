"""Fast offline content contracts. No Node, browser, media or board required."""
import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('presentation', ROOT / 'presentation.py')
presentation = importlib.util.module_from_spec(spec)
spec.loader.exec_module(presentation)


class PresentationTests(unittest.TestCase):
    def setUp(self):
        self.story = presentation.load('story.json')

    def test_visual_beats_reference_exact_cues(self):
        beats = presentation.load('visual-beats.json')
        cues = {cue['id']:cue for scene in presentation.load('narration-cues.json')['scenes'] for cue in scene['cues']}
        self.assertTrue(set(beats['workflow']).issubset(cues))
        self.assertTrue(all(isinstance(stage,int) and 0 <= stage <= 5 for stage in beats['workflow'].values()))
        self.assertIn('does not rerun the tests',cues['scene-08-sentence-07']['text'])
        self.assertEqual(beats['workflow']['scene-08-sentence-07'],4)
        self.assertEqual(beats['workflow']['scene-08-sentence-05-clause-02'],2)
        self.assertEqual(beats['workflow']['scene-08-sentence-05-clause-03'],3)
        self.assertTrue(cues[beats['performance_measure_loop']]['text'].startswith('PMON and performance counters close the loop'))

    def test_checked_in_timeline(self):
        self.assertEqual(presentation.validate(self.story), 523)
        self.assertEqual(len(self.story['scenes']), 11)

    def test_reject_gap_overlap_and_duplicate(self):
        for field,value in [('startSeconds',1),('number',2),('durationSeconds',0)]:
            data=copy.deepcopy(self.story)
            data['scenes'][0][field]=value
            with self.assertRaises(ValueError): presentation.validate(data)

    def test_reject_nonfinite_and_stale_counts(self):
        data=copy.deepcopy(self.story)
        data['scenes'][0]['durationSeconds']=float('nan')
        with self.assertRaises(ValueError): presentation.validate(data)
        data=copy.deepcopy(self.story)
        data['scenes'][0]['spokenWordCount']+=1
        with self.assertRaises(ValueError): presentation.validate(data)

    def test_many_feature_groups_and_sources(self):
        for scene in self.story['scenes'][2:6]:
            self.assertGreaterEqual(len(scene['featureGroups']),4)
            self.assertTrue(scene['sources'])
        linux=self.story['scenes'][5]
        inventory=json.dumps(linux)
        for feature in ['CSR','PMON','crossing','TLB','DMA']: self.assertIn(feature,inventory)

    def test_performance_metrics_are_separated(self):
        evidence=presentation.load('performance.json')
        self.assertGreaterEqual(len(evidence['milestones']),9)
        for item in evidence['milestones']:
            self.assertTrue(item['source_url'].startswith('https://'))
            for metric in item['matched_boot_simulation']:
                self.assertEqual(metric['metric'],'weighted_linux_boot_phase_ipc')
                self.assertIn(metric['tier'],['fast','standard'])
                self.assertEqual(len(metric['before_commit']),40)
                self.assertEqual(len(metric['after_commit']),40)
                self.assertTrue(metric['identity'])
        for item in evidence['physical_donut_observations']:
            self.assertEqual(item['comparison_status'],'absolute_observation_not_matched_delta')

    def test_source_size_snapshot_has_exact_provenance(self):
        size=presentation.load('project-size.json')
        self.assertEqual(size['snapshot_commit'],'67490977a5b7313a39a1082006f230249d8b433b')
        self.assertEqual([p['rtl_nonblank_lines'] for p in size['projects']],[1043,6243,9295,22749])
        for project in size['projects']:
            self.assertEqual(len(project['source_blob_sha']),40)
            self.assertEqual(project['total_project_nonblank_lines'],sum(v['loc'] for v in project['categories'].values()))
            self.assertTrue(project['source_url'].startswith('https://github.com/'))

    def test_assets_must_be_local_and_present(self):
        with tempfile.TemporaryDirectory() as d:
            public=Path(d)
            (public/'voice.wav').write_bytes(b'test')
            self.assertEqual(presentation.media_path(public,'voice.wav'),public/'voice.wav')
            for bad in ['../secret','/etc/passwd','https://example.com/a.wav','missing.wav','a\\b.wav']:
                with self.assertRaises(ValueError): presentation.media_path(public,bad)

    def test_media_duration_and_overlap_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            public=Path(d); (public/'clip.mp4').write_bytes(b'test')
            with patch('subprocess.check_output',return_value='{"format":{"duration":"60"}}'):
                props={'narration':{'1':{'src':'clip.mp4','durationSeconds':60}}}
                with self.assertRaises(ValueError): presentation.validate_media(self.story,props,public)
                clip={'src':'clip.mp4','offsetSeconds':0,'durationSeconds':10,'trimBeforeSeconds':0,'label':'Test'}
                presentation.validate_media(self.story,{'clips':{'7':[clip]}},public)
                with self.assertRaises(ValueError): presentation.validate_media(self.story,{'clips':{'7':[clip,clip]}},public)
                clip['trimBeforeSeconds']=55
                with self.assertRaises(ValueError): presentation.validate_media(self.story,{'clips':{'7':[clip]}},public)

    def test_recorded_cues_match_canonical_story(self):
        manifest=presentation.load('narration-cues.json')
        self.assertEqual(presentation.validate_cues(self.story,manifest),84)
        for field,value in [('start_seconds',-1),('text','wrong')]:
            changed=copy.deepcopy(manifest)
            changed['scenes'][0]['cues'][0][field]=value
            with self.assertRaises(ValueError): presentation.validate_cues(self.story,changed)

    def test_reject_bad_cue_clock_coverage_and_duration(self):
        manifest=presentation.load('narration-cues.json')
        for field,value in [('sample_rate',48000)]:
            changed=copy.deepcopy(manifest);changed[field]=value
            with self.assertRaises(ValueError): presentation.validate_cues(self.story,changed)
        changed=copy.deepcopy(manifest);changed['scenes'][1]=changed['scenes'][0]
        with self.assertRaises(ValueError): presentation.validate_cues(self.story,changed)
        changed=copy.deepcopy(manifest);changed['scenes'][0]['duration_seconds']=float('nan')
        with self.assertRaises(ValueError): presentation.validate_cues(self.story,changed)

    def test_empty_media_is_supported(self):
        presentation.validate_media(self.story,{'motion':False,'narration':{},'clips':{}},ROOT/'public')


if __name__ == '__main__': unittest.main()
