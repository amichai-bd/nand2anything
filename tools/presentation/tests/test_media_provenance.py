"""Prepared props must not outlive their exact story, cue or audio inputs."""
import copy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import presentation


class MediaProvenance(unittest.TestCase):
    def test_stale_story_cues_and_same_duration_audio_rejected(self):
        story=presentation.load('story.json');manifest=presentation.load('narration-cues.json')
        manifest['scenes'][0]['sha256']=hashlib.sha256(b'test').hexdigest()
        first=manifest['scenes'][0]
        props={'storyRevision':presentation.story_snapshot(story),'narrationManifestSha256':presentation.manifest_fingerprint(manifest),'narration':{'1':{'src':'voice.wav','sha256':first['sha256'],'durationSeconds':first['duration_seconds']}},'narrationCues':{'1':presentation.cue_props(first)}}
        with tempfile.TemporaryDirectory() as d:
            public=Path(d);audio=public/'voice.wav';audio.write_bytes(b'test')
            with patch.object(presentation,'load',return_value=manifest),patch('subprocess.check_output',return_value=json.dumps({'format':{'duration':str(first['duration_seconds'])}})):
                presentation.validate_media(story,props,public)
                stale=copy.deepcopy(props);stale['storyRevision'][0]['narration']='Old script'
                with self.assertRaisesRegex(ValueError,'Stale story props'):presentation.validate_media(story,stale,public)
                stale=copy.deepcopy(props);stale['narrationCues']['1'][0]['text']='Wrong cue'
                with self.assertRaisesRegex(ValueError,'Stale audio hash or cue'):presentation.validate_media(story,stale,public)
                audio.write_bytes(b'tEst')
                with self.assertRaisesRegex(ValueError,'Narration file changed'):presentation.validate_media(story,props,public)


if __name__=='__main__':unittest.main()
