"""Fast source-list and geometry guards for the separate IHP edge options."""
import json
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[4]
SDP = "src/common/rtl/n2a_sdp_ram_ihp_edge.sv"
SYNC = "src/common/rtl/n2a_sync_ram_ihp_edge.sv"
TDP = "src/common/rtl/n2a_tdp_ram_ihp_edge.sv"
DC = "src/common/rtl/n2a_sdp_ram_dc_ihp_edge.sv"
MODEL = "src/common/dv/memory/n2a_ihp_edge_2p_model.sv"
DC_MODEL = "src/common/dv/memory/n2a_ihp_dc_2p_model.sv"
GROUPS = (
    (SDP, "src/common/rtl/n2a_sdp_ram_portable.sv", "src/common/rtl/n2a_sdp_ram_intel.sv"),
    (SYNC, "src/common/rtl/n2a_sync_ram.sv", "src/common/rtl/n2a_sync_ram_intel.sv", "src/common/rtl/n2a_sync_ram_asic.sv"),
    (TDP, "src/common/rtl/n2a_tdp_ram_portable.sv", "src/common/rtl/n2a_tdp_ram_intel.sv"),
    (DC, "src/common/rtl/n2a_sdp_ram_dc_portable.sv", "src/common/rtl/n2a_sdp_ram_dc_intel.sv"),
)


def public_ports(text, module):
    start = re.search(rf"module {module}\s*#", text).start()
    body = text[start:].split("\n);", 1)[0]
    return re.findall(r"(?:input|output)\s+logic\s+(?:\[[^\n]+\]\s+)?(\w+)", body)


class IHPBackendSourceTests(unittest.TestCase):
    def test_public_ports_match_portable_contracts(self):
        for edge, portable, *_ in GROUPS:
            edge_text, portable_text = [(ROOT / path).read_text() for path in (edge, portable)]
            modules = re.findall(r"^module\s+(\w+)", edge_text, re.M)
            self.assertEqual(modules, re.findall(r"^module\s+(\w+)", portable_text, re.M))
            for module in modules:
                self.assertEqual(public_ports(edge_text, module), public_ports(portable_text, module))
            self.assertNotIn("`ifdef", edge_text)
            self.assertNotIn("`ifndef", edge_text)
            self.assertNotIn("RM_IHPSG13_1P", edge_text)

    def test_registry_selects_one_backend_per_contract(self):
        targets = json.loads((ROOT / "cfg/targets.json").read_text())["targets"]
        for name, target in targets.items():
            sources = set(target["sources"])
            for group in GROUPS:
                self.assertLessEqual(len(sources.intersection(group)), 1, name)
            if SYNC in sources or TDP in sources:
                self.assertIn(SDP, sources, name)
            if SDP in sources and DC not in sources:
                self.assertIn(MODEL, sources, name)
                self.assertNotIn(DC_MODEL, sources, name)
            if DC in sources:
                self.assertIn(DC_MODEL, sources, name)
                self.assertNotIn(MODEL, sources, name)

    def test_models_remain_dv_only(self):
        for path in ROOT.glob("src/*/cfg/*quartus*.json"):
            text = path.read_text()
            for forbidden in (MODEL, DC_MODEL, SDP, SYNC, TDP, DC):
                self.assertNotIn(forbidden, text, str(path))
        for path in ROOT.glob("src/*/asic/**/*.mk"):
            text = path.read_text()
            for forbidden in (MODEL, DC_MODEL):
                self.assertNotIn(forbidden, text, str(path))

    def test_models_reject_same_clock_physical_collisions(self):
        text = (ROOT / MODEL).read_text()
        self.assertIn("if (A_MEN && B_MEN && A_ADDR == B_ADDR)", text)
        self.assertIn("simultaneous same-address physical access", text)
        self.assertNotIn("same-address physical access", (ROOT / DC_MODEL).read_text())


if __name__ == "__main__":
    unittest.main()
