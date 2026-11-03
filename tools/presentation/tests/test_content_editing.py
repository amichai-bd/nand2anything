"""Offline editing contracts, without TTS imports or private media."""
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import edit_content
import presentation
from inference_contract import verify_models


class ContentEditing(unittest.TestCase):
    def setUp(self):
        self.raw=(ROOT/'data/story.json').read_bytes()
        self.story=json.loads(self.raw)
        self.manifest=json.loads((ROOT/'data/narration-cues.json').read_text())

    def test_sync_metadata_and_captions(self):
        story=copy.deepcopy(self.story);story['targetDuration']='stale';story['scenes'][0]['spokenWordCount']=0
        fixed=edit_content.story_metadata(story)
        self.assertEqual(fixed['targetDuration'],'8:43')
        self.assertEqual(fixed['scenes'][0]['spokenWordCount'],len(fixed['scenes'][0]['narration'].split()))
        srt=edit_content.captions(fixed,self.manifest)
        self.assertIn('00:00:00,250 -->',srt)
        self.assertEqual(srt.count(' --> '),84)
        self.assertIn('00:08:36,059 -->',srt)

    def test_stale_source_requires_explicit_reconciliation(self):
        raw=json.dumps(self.story,ensure_ascii=False).encode()
        with self.assertRaisesRegex(ValueError,'Story changed'):edit_content.adopt(raw,self.manifest)
        result=edit_content.adopt(raw,self.manifest,reconcile=True)
        self.assertEqual(result['timeline_source_sha256'],hashlib.sha256(raw).hexdigest())
        changed=copy.deepcopy(self.story);changed['scenes'][0]['narration']+=' Extra.'
        changed=edit_content.story_metadata(changed)
        with self.assertRaisesRegex(ValueError,'Cue text'):edit_content.adopt(json.dumps(changed).encode(),self.manifest,reconcile=True)

    def test_partial_merge_keeps_complete_unchanged_entries(self):
        partial=copy.deepcopy(self.manifest);partial['scenes']=partial['scenes'][:1]
        merged=edit_content.merge_partial(self.manifest,partial)
        self.assertEqual(len(merged['scenes']),11)
        self.assertEqual(merged['scenes'][1]['sha256'],self.manifest['scenes'][1]['sha256'])
        edit_content.adopt(self.raw,merged)
        partial['voice']='different'
        with self.assertRaisesRegex(ValueError,'voice'):edit_content.merge_partial(self.manifest,partial)

    def test_model_identity_is_enforced(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory);(path/'kokoro-v1.0.onnx').write_bytes(b'not the pinned model')
            with self.assertRaisesRegex(ValueError,'Unexpected model identity'):verify_models(path)


if __name__=='__main__':unittest.main()

class MontageReconciliation(unittest.TestCase):
    def test_changed_montage_slots_cannot_reuse_old_audio(self):
        story=presentation.load('story.json');manifest=presentation.load('narration-cues.json')
        story['scenes'][6]['narrationSegments'][1]['offsetSeconds']+=1
        with self.assertRaisesRegex(ValueError,'Montage speech slots changed'):
            edit_content.adopt(json.dumps(story).encode(),manifest,reconcile=True)
