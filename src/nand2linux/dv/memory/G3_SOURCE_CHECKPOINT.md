# G3 controller-only source checkpoint

Base7773c304; source preparation, **not HDL execution or full G3 closure**.
Owning current facts: platform MAS CPU/caches/memory, canonical
`n2l_sdram_pkg.sv` and `n2l_sdram_ctrl.sv`; actual existing
`dv/memory/n2l_sdram_model.sv`. All are unchanged. The fixture instantiates
only that controller and model, no retained product controller, memory
controller, CPU, ROM, preload or storage backdoor.

## Public observations and oracle

The Python driver observes request_valid/request_ready immediately BEFORE
each controller rising edge; it never substitutes post-edge ready. Accepted
operations enter an independent byte dictionary and command/response queues.
Inputs change while busy with valid0 to test capture of accepted payloads.
During a96-operation stress stream valid remains1, and the next payload is
selected only after acceptance, remaining stable during backpressure.

The actual SDRAM device samples the actual pins at controller falling edges
(DRAM_CLK rising). Python observes those settled pins after that edge and
checks command/address/bank, all8 write halfwords, and both DQM bits per beat.
There is no hierarchical state/counter/array read or expected value obtained
from device storage. Responses must exactly match the independent dictionary;
writes cannot produce responses, reads respond once, and every accepted
operation produces exactly one owned column command. The existing pin model
continues to assert its own protocol and timing checks; they are not waived.

Initialization starts from a real reset and waits all5000 unreset controller
cycles before PRECHARGE ALL, exactly8 initialization REFRESH commands, then
MODE0x023/bank0. No controller readiness is permitted before initialization.
The model does not have a hardware reset contract, so this test uses only
its initial epoch, not a guessed reset/reinitialize behavior.

Refresh age derives from observed REFRESH pins, not refresh_count/model counters.
The initialization8 are kept separate from periodic commands. Every observed
edge after MODE must remain within195 clocks of the last actual REFRESH;
successive periodic commands cannot occur before160 clocks. If public idle
is high but ready is low after initialization, the next sampled device command
must be REFRESH with no accepted request. At least3 such witnesses must occur
under continuously asserted valid. Public diagnostic counters corroborate the
command observations only; controller refresh_count is checked with its
one-edge publication relationship, not used as the refresh oracle.
Independently, an idle controller must deassert ready after160 age clocks
plus the one controller edge completing the last observed MODE/REFRESH command;
otherwise an always-ready implementation could hide from a ready-low-only check.

## Directed matrix

| Subject | Stimulus and independent check |
| --- | --- |
| Geometry | All4 banks; row0 first/last line, row1 first line, row8191 last line; byte offsets0,0x7f0,0x800,0xfffff0 within each16MiB bank |
| Full line | Unique8-halfword patterns written through pins then read back |
| Masking | Every16 byte-enable position alone, zero, full,0x5555,0xaaaa; every unselected byte retains prior initialized contents |
| Capture | Change invalid busy inputs while pins continue to match captured request |
| Sustained demand |96 valid-contiguous operations, mixed reads/writes and masks, refresh arbitration and exact ownership |
| Silence |400 more cycles with no request; no duplicate response/phantom column; refresh remains bounded |
| Totals |168 accepted operations:68 writes,100 reads; initialization8 separately counted |

This is20 mask patterns, not exhaustive enumeration of65536 masks. Every
halfword is initialized by a full write before a masked write/read. The strict
pin model uses ALLOW_UNWRITTEN=0 and must report zero unwritten reads.

## Proposed registry entry (firstmate integration, not yet registered)

```json
{
  "n2l_sdram_g3_directed": {
    "kind": "cocotb",
    "description": "Canonical controller CL2 public-pin initialization, byte masks, geometry and loaded refresh",
    "top": "n2l_sdram_g3_fixture",
    "sources": [
      "src/nand2linux/rtl/core/n2l_pkg.sv",
      "src/nand2linux/rtl/ls/n2l_sdram_pkg.sv",
      "src/nand2linux/rtl/ls/n2l_sdram_ctrl.sv",
      "src/nand2linux/dv/memory/n2l_sdram_model.sv",
      "src/nand2linux/dv/memory/n2l_sdram_g3_fixture.sv"
    ],
    "clock_hz": 25000000,
    "timeout_seconds": 60,
    "test_module": "src.nand2linux.dv.memory.test_sdram_g3",
    "testcase": "canonical_sdram_directed",
    "default_seed": 102,
    "max_cycles": 20000,
    "public_depth": 1
  }
}
```

No diagnostic-control file or new waiver is included. The first strict frontend
inventory is a separate gate; any package/control/fixture warning requires its
exact source-bound disposition before a claimed warning-clean execution.
Controller period40ns (25MHz), falling-edge device clock, captureCL2,
refresh160/195 are explicit. Model timing is **not** board timing:
board12.5MHz/CL-1 capture/refresh62/deadline97 remains separate.

The shared style inventory adds exactly this new fixture path and `dram_dq`:
the controller and device both drive the actual resolved16-bit bus, which must
remain `tri`. A focused test rejects a different net or different file path;
this is not a blanket net-type or warning exemption.

The20k cap includes initialization and all scenario cycles; each individual
operation additionally has a250-cycle acceptance/completion bound. Cocotb has
a1ms simulated-time limit; the tighter20k-cycle limit is authoritative. Normal
sequence is expected below10k clocks but no measured count is claimed before
execution. The whole target wall budget remains60s, not automatically enlarged.

## Proposed owning-DV addition and remaining G3

Platform/DV should link this public-pin contract as the controller-only G3
slice after registry integration. Coverage does not include mem_ctrl three-way
arbitration, posted forwarding/order, pre-initialization queued requests or
SoC consumers. Those require the separately assigned composed boundary.
Neither this source checkpoint nor future controller-only PASS retires those
obligations, proves board capture, or authorizes native/device execution.

Host sanity checks (no simulator):

```sh
python3 -B -Werror -m unittest src.nand2linux.dv.memory.test_sdram_g3_oracle -v
python3 tools/style/rtl_style.py check --project nand2linux
```

Host tests reject bad initialization order/length, wrong geometry, swapped
write beats/DQM, extra/write responses, uninitialized reads and pin refresh
deadline violations. They prove the oracle can reject those synthetic errors,
not that actual RTL has met this contract.
