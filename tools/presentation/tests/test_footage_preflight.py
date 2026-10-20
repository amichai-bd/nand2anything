"""Verify excerpt preparation never overwrites any input, even reordered clips."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import prepare_footage

class FootagePreflightTests(unittest.TestCase):
    def test_cross_clip_overwrite_rejected_before_ffmpeg(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);public=root/'public';excerpts=public/'excerpts';excerpts.mkdir(parents=True)
            (excerpts/'scene-7-clip-01.mp4').write_bytes(b'one')
            (excerpts/'scene-7-clip-02.mp4').write_bytes(b'two')
            props={'clips':{'7':[{'src':'excerpts/scene-7-clip-02.mp4'},{'src':'excerpts/scene-7-clip-01.mp4'}]}}
            source=root/'props.local.json';source.write_text(json.dumps(props))
            with patch.object(prepare_footage,'HERE',root),patch.object(prepare_footage,'load',return_value={}),patch.object(prepare_footage,'validate_media'),patch.object(sys,'argv',['prepare_footage','--props',str(source),'--output',str(root/'out.local.json')]),patch('subprocess.run') as run:
                with self.assertRaisesRegex(ValueError,'overwrite an input'):prepare_footage.main()
                run.assert_not_called()
            self.assertEqual((excerpts/'scene-7-clip-01.mp4').read_bytes(),b'one')
            self.assertEqual((excerpts/'scene-7-clip-02.mp4').read_bytes(),b'two')

if __name__=='__main__':unittest.main()
