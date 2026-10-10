"""Original games build reproducibly from committed source with recorded hashes."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from src.nand2mario.tools import sw_games

ROOT = Path(__file__).resolve().parents[4]


class GamesTests(unittest.TestCase):
    def test_each_game_matches_recorded_sha256(self):
        (ROOT / 'workdir').mkdir(exist_ok=True)
        games = sw_games.load()
        self.assertEqual(sorted(games), ['springtrail', 'stackdrop'])
        with tempfile.TemporaryDirectory(dir=ROOT / 'workdir') as tmp:
            for name, game in games.items():
                sw_games.build(name, Path(tmp) / name)
                image = (Path(tmp) / name / 'program.gb').read_bytes()
                self.assertEqual(hashlib.sha256(image).hexdigest(), game['image_sha256'], name)
                self.assertEqual(image[0x134:0x134 + len(game['title'])], game['title'].encode())

    def test_every_ported_file_has_a_manifest_entry(self):
        manifest = json.loads((ROOT / 'src/nand2mario/cfg/sw-import.json').read_text())
        listed = {item['destination'] for item in manifest['files']}
        ported = {str(p.relative_to(ROOT)) for p in (ROOT / 'src/nand2mario/sw/games').rglob('*') if p.is_file()}
        self.assertEqual(ported - listed, set())

    def test_scenarios_press_start_and_right(self):
        for name, game in sw_games.load().items():
            labels = {label: mask for label, mask, _ in game['scenario']}
            self.assertEqual((labels['start'], labels['right']), (0x80, 0x01), name)

    def test_unknown_game_is_rejected(self):
        with self.assertRaises(ValueError):
            sw_games.build('menu', ROOT / 'workdir/never', dry_run=True)


if __name__ == '__main__':
    unittest.main()
