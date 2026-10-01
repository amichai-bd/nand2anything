"""Internal report runner reusing the shared Linux descendant owner."""
import json
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'build'))
from process_worker import run_owned

if __name__ == '__main__':
    request = json.loads(Path(sys.argv[1]).read_text())
    result = run_owned(request['argv'], Path(request['cwd']), request['timeout'], Path(request['log']))
    Path(request['result']).write_text(json.dumps(result))
    raise SystemExit(0 if result['result'] == 'PASS' else 1)
