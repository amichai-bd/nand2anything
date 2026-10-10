"""Execute the product PLRU combinational blocks against the legacy heap walk.

Extraction keeps this oracle tied to the implementation, without exporting a
verification-only port or maintaining a second copy of the new logic. All
states (including the unused high bit) and all touch ways are enumerated for
WAY_WIDTH 1..4; width 5 exercises a larger geometry with deterministic states.
"""
import os
from pathlib import Path
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[4]
SOURCE = ROOT / 'src/nand2linux/rtl/ls/n2l_cache_pipe.sv'


def harness():
    source = SOURCE.read_text()
    victim = source[source.index('    genvar plru_level;'):source.index('    // An access (the hit way')]
    touch = source[source.index('    always_comb begin : plru_touch'):source.index('    assign set_ways_lru_Q2H')]
    blocks = (victim + touch).replace('rd_data_set_rsp_Q2H.mru', 'mru')
    return '''module plru_probe #(parameter int WAY_WIDTH = 1)(output logic done);
    localparam int NUM_WAYS = 1 << WAY_WIDTH;
    logic [NUM_WAYS-1:0] mru, plru_victim_Q2H, plru_touched_Q2H;
    logic hit_Q2H;
    logic [WAY_WIDTH-1:0] way_tag_enc_match_Q2H, set_ways_enc_victim_Q2H;
''' + blocks + '''
    initial begin
        int unsigned leaf, node, legacy_prefix, legacy_node;
        logic [NUM_WAYS-1:0] touched;
        done = 0;
        for (int unsigned state = 0; state < ((WAY_WIDTH <= 4) ? (1 << NUM_WAYS) : 4096); state++) begin
            mru = NUM_WAYS'((WAY_WIDTH <= 4) ? state : (state * 32'h9e3779b9));
            for (int unsigned way = 0; way < NUM_WAYS; way++) begin
                for (int mode = 0; mode < 2; mode++) begin
                    hit_Q2H = 1'(mode);
                    // Deliberately different unselected input proves the hit/fill mux.
                    way_tag_enc_match_Q2H = WAY_WIDTH'(mode != 0 ? way : (way ^ 1));
                    set_ways_enc_victim_Q2H = WAY_WIDTH'(mode != 0 ? (way ^ 1) : way);
                    #1;
                    node = 0;
                    legacy_prefix = 0;
                    for (int level = 0; level < WAY_WIDTH; level++) begin
                        legacy_node = (1 << level) - 1 + legacy_prefix;
                        if (legacy_node >= NUM_WAYS - 1) $fatal(1, "node bound");
                        legacy_prefix = (legacy_prefix << 1) | 32'(mru[legacy_node]);
                        node = 2 * node + 1 + 32'(mru[node]);
                    end
                    leaf = node - (NUM_WAYS - 1);
                    if (legacy_prefix != leaf || plru_victim_Q2H != (NUM_WAYS'(1) << leaf))
                        $fatal(1, "victim width=%0d state=%h", WAY_WIDTH, mru);
                    touched = mru;
                    node = 0;
                    for (int level = WAY_WIDTH-1; level >= 0; level--) begin
                        touched[node] = !way[level];
                        node = 2 * node + 1 + 32'(way[level]);
                    end
                    if (plru_touched_Q2H != touched)
                        $fatal(1, "touch width=%0d state=%h way=%0d hit=%0d", WAY_WIDTH, mru, way, mode);
                end
            end
        end
        $display("PASS WAY_WIDTH=%0d victim and every hit/fill touch", WAY_WIDTH);
        done = 1;
    end
endmodule
module plru_equivalence;
    logic [4:0] done;
    for (genvar width = 1; width <= 5; width++) begin : widths
        plru_probe #(.WAY_WIDTH(width)) probe(done[width-1]);
    end
    initial begin
        wait (&done);
        $finish;
    end
endmodule
'''


class PlruEquivalence(unittest.TestCase):
    def test_product_blocks_against_heap_and_legacy_walk(self):
        verilator = os.environ.get('VERILATOR', 'verilator')
        self.assertIsNotNone(shutil.which(verilator), 'Verilator is required')
        out = ROOT / 'workdir/plru-equivalence'
        out.mkdir(parents=True, exist_ok=True)
        sv = out / 'plru_equivalence.sv'
        sv.write_text(harness())
        command = [verilator, '--binary', '--timing', '--assert', '--top-module',
                   'plru_equivalence', '--Mdir', str(out / 'obj'), str(sv)]
        with (out / 'build.log').open('w') as log:
            result = subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, timeout=180)
        self.assertEqual(result.returncode, 0, (out / 'build.log').read_text())
        result = subprocess.run([str(out / 'obj/Vplru_equivalence')], cwd=ROOT,
                                capture_output=True, text=True, timeout=60)
        (out / 'run.log').write_text(result.stdout + result.stderr)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for width in range(1, 6):
            self.assertIn(f'PASS WAY_WIDTH={width}', result.stdout)


if __name__ == '__main__':
    unittest.main()
