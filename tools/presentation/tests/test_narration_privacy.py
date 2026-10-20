"""Check the opt-out ordering without importing or running the TTS stack."""
import ast
import pathlib
import unittest


class NarrationPrivacy(unittest.TestCase):
    def test_telemetry_is_disabled_before_runtime_import(self):
        path=pathlib.Path(__file__).resolve().parents[1]/'generate_narration.py'
        tree=ast.parse(path.read_text())
        opt_out=[]; runtime_import=[]
        for index,node in enumerate(tree.body):
            if isinstance(node,ast.Assign) and isinstance(node.value,ast.Constant) and node.value.value=='1':
                for target in node.targets:
                    if isinstance(target,ast.Subscript) and ast.unparse(target)=='os.environ[\'ORT_DISABLE_TELEMETRY\']':opt_out.append(index)
            if isinstance(node,ast.Import) and any(a.name=='onnxruntime' for a in node.names):runtime_import.append(index)
            if isinstance(node,ast.ImportFrom) and node.module=='kokoro_onnx':runtime_import.append(index)
        self.assertEqual(len(opt_out),1)
        self.assertTrue(runtime_import)
        self.assertLess(opt_out[0],min(runtime_import))


if __name__=='__main__':unittest.main()
