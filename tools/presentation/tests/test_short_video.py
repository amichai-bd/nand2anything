import copy,hashlib,json,sys,unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import short_video
class ShortVideoTests(unittest.TestCase):
 def test_separate_short_story_has_footage_and_honest_hack_label(self):
  story=short_video.read(short_video.STORY)
  self.assertEqual([s['key'] for s in story['scenes']],['hook','factory','tetris','mario','doom','linux','workflow','closing'])
  self.assertTrue(all(s['clip']['src'].startswith('footage/') for s in story['scenes']))
  self.assertIn('not Tetris',story['scenes'][2]['clip']['label'])
  self.assertEqual(story['voice']['id'],'am_michael')
 def test_final_short_cues_bind_script_and_voice(self):
  story=short_video.read(short_video.STORY);manifest=short_video.read(short_video.CUES)
  if not manifest['scenes']:self.skipTest('Narration generation not yet adopted')
  short_video.validate(story,manifest)
  bad=copy.deepcopy(manifest);bad['voice']='af_heart'
  with self.assertRaisesRegex(ValueError,'male'):short_video.validate(story,bad)
  bad=copy.deepcopy(manifest);bad['source_sha256']='stale'
  with self.assertRaisesRegex(ValueError,'Stale'):short_video.validate(story,bad)
  bad=copy.deepcopy(story);bad['scenes'][0]['beats'].append('Unmeasured beat')
  with self.assertRaisesRegex(ValueError,'exact sentence'):short_video.validate(bad,manifest)
 def test_prepare_resizes_candidate_before_validation_without_mutating_inputs(self):
  story=short_video.read(short_video.STORY);original=copy.deepcopy(story)
  manifest={'source_sha256':'old','scenes':[{'number':s['number'],'duration_seconds':20.2} for s in story['scenes']]}
  with patch.object(short_video,'validate') as check:
   candidate,_,_=short_video.prepare_candidate(story,manifest)
   self.assertEqual(candidate['durationSeconds'],176)
   self.assertEqual(candidate['scenes'][0]['durationSeconds'],22)
   self.assertEqual(check.call_args.args[0],candidate)
  self.assertEqual(story,original)
  with patch.object(short_video,'validate',side_effect=ValueError('reject candidate')):
   with self.assertRaisesRegex(ValueError,'reject candidate'):short_video.prepare_candidate(story,manifest)
  self.assertEqual(story,original)
