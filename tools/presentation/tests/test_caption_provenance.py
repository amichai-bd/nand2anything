"""A same-duration stale movie must not receive current subtitles."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from mux_captions import verify_receipt

class CaptionProvenance(unittest.TestCase):
    def test_exact_movie_and_story_cue_identity_required(self):
        with tempfile.TemporaryDirectory() as d:
            movie=Path(d)/'Technical.mp4';movie.write_bytes(b'movie')
            receipt={'renders':[{'filename':movie.name,'sha256':hashlib.sha256(movie.read_bytes()).hexdigest()}],'source_sha256':{name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in ['data/story.json','data/narration-cues.json']}}
            verify_receipt(movie,receipt)
            receipt['source_sha256']['data/narration-cues.json']='stale'
            with self.assertRaisesRegex(ValueError,'different story/cues'):verify_receipt(movie,receipt)
            movie.write_bytes(b'other')
            with self.assertRaisesRegex(ValueError,'does not match'):verify_receipt(movie,receipt)
