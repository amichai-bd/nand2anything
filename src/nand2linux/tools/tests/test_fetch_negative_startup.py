"""A real builder refusal cannot reuse an old canonical negative witness."""
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import uuid

from src.nand2linux.tools import n2l_fetch_negative as negative
from .test_fetch_negative import sample


class FreshNegativeStartup(unittest.TestCase):
    def test_stale_artifact_and_real_startup_refusal(self):
        root=negative.ROOT
        out=root/'workdir/fetch-negative-startup'/uuid.uuid4().hex
        build=out/'build'
        stale=build/'cocotb'/negative.TARGET/'test.log'
        stale.parent.mkdir(parents=True)
        stale.write_text(sample())
        original=negative.owned_run
        commands=[]
        def refuse_current_test(command,log):
            actual=list(command)
            if 'test' in command:actual[-1]='issue374_nonexistent_negative_target'
            commands.append(dict(requested=command,executed=actual))
            return original(actual,log)
        local_db=root/'workdir/issue-374-runs.sqlite3'
        argv=['n2l_fetch_negative','--output',str(out),'--workdir',str(build)]
        status=0
        with patch.dict(os.environ,{'N2A_RUN_DB':str(local_db)}),patch.object(sys,'argv',argv), \
             patch.object(negative,'owned_run',refuse_current_test):
            try:negative.main()
            except SystemExit as error:status=error.code
        result=json.loads((out/'qualification.json').read_text())
        (out/'test-command.json').write_text(json.dumps(commands,indent=2)+'\n')
        # These are actual nested builder statuses, not a mocked simulator.
        self.assertEqual(result['receipts']['compile']['code'],0)
        self.assertEqual(result['receipts']['test']['code'],2)
        self.assertIn("unknown target 'issue374_nonexistent_negative_target'",(out/'test.out').read_text())
        self.assertFalse(result['accepted'],'stale canonical log qualified a current builder refusal')
        self.assertEqual(status,1)
        self.assertEqual(stale.read_text(),sample())
        self.assertNotEqual(Path(result['test_log']),stale)
        self.assertFalse(Path(result['test_log']).exists())
        self.assertIsNone(result['test_log_sha256'])
