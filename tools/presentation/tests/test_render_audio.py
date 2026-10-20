"""Optional signal QA unit tests, skipped when voice numpy dependency is absent."""
import importlib.util
import sys
from pathlib import Path
import unittest

HAS_NUMPY=importlib.util.find_spec('numpy') is not None
if HAS_NUMPY:
    import numpy as np
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    from qa_render import correlation

@unittest.skipUnless(HAS_NUMPY,'Optional numpy dependency not installed')
class AudioQATests(unittest.TestCase):
    def test_identical_signal(self):
        x=np.array([0,.1,-.2,.3],dtype=np.float32)
        self.assertAlmostEqual(correlation(x,x),1,places=6)

    def test_silent_cue_cannot_pass_as_nan(self):
        x=np.array([0,.1,-.2,.3],dtype=np.float32)
        with self.assertRaises(ValueError):correlation(x,np.zeros_like(x))

    def test_nonfinite_cue_rejected(self):
        x=np.array([0,.1,-.2,.3],dtype=np.float32)
        with self.assertRaises(ValueError):correlation(x,np.full_like(x,np.nan))

if __name__=='__main__':unittest.main()
