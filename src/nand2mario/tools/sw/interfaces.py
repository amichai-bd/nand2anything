"""CPU software placement facts; no generated donor package dependency."""
import json
from pathlib import Path
_FACTS = json.loads((Path(__file__).resolve().parents[2] / 'cfg/cpu-software.json').read_text())
globals().update(_FACTS)
PROFILE_IDS = {'dmg-direct-v1': 1}
IMAGE_BYTES = {'dmg-direct-v1': 32768}
CARTRIDGE_BYTES = {'dmg-direct-v1': bytes([0, 0, 0])}
