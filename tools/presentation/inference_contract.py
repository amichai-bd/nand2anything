"""Pinned local model identity; no inference dependencies or network actions."""
import hashlib

MODEL_HASHES={
    'kokoro-v1.0.onnx':'7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5',
    'voices-v1.0.bin':'bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d',
}


def verify_models(directory):
    for name,expected in MODEL_HASHES.items():
        path=directory/name
        if hashlib.sha256(path.read_bytes()).hexdigest()!=expected:
            raise ValueError(f'Unexpected model identity: {name}; use the documented pinned upstream files')
    return directory/'kokoro-v1.0.onnx',directory/'voices-v1.0.bin'
