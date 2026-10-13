# nand2mario ASIC chip verification

The chip is verified in Verilator against the existing system, not against
a second model: the [chip lockstep](#n2m_chip-lockstep) holds every chip pin
equal to the reference `n2m_system` on every edge, and the
[memory ASIC backend](../memory/DV.md#asic-backend) targets prove the SRAM
mapping against the existing system oracles. Flow runs (`asic.py`) are local
evidence recorded in the PR; they do not run in `ci-gate`.

## `n2m_chip` lockstep

Target `n2m_chip` (top
[`n2m_chip_fixture`](../../../../src/nand2mario/dv/system/n2m_chip_fixture.sv),
seed 585, bound 3,000,000 edges, `UART_CLKS_PER_BIT` 8), image from
`system_regression.py --program chip` (the
[background program](../system/DV.md#n2m_system-background-frame)).

| Part | Role |
| --- | --- |
| `u_chip` | `n2m_chip` with the behavioral [pad models](../../../../src/nand2mario/dv/system/n2m_chip_pads.sv) (zero delay) and the portable RAM backend. |
| `u_device` | External cartridge device: `n2m_cartridge_backing` (32 KiB ROM, 8 KiB RAM) on the cartridge pins; always ready, answers on the next edge. Its load port is the bench preload only. |
| `u_ref` | Reference `n2m_system` as in `n2m_system_background` (on-chip backing, display tier), behind the same reset and button synchronizer modules as the chip core. |

Method and checks:

- Power-up: the same seeded garbage goes into each reference/chip store pair (VRAM, WRAM, OAM, HRAM, backing ROM and RAM). The pin reset rises before the first clock edge; one preload port fills both cartridge stores during reset, then reset releases.
- Lockstep (fixture assertion, every edge after the synchronized reset): `{uart_tx, pixel_valid, pixel_shade, line_start, frame_start}` pins equal the reference outputs.
- The program halts after its VBlank with no fault or lock; the cartridge pins carried more than 1,000 reads and no write.
- One full frame read from the pixel pins, with x and y rebuilt from the markers only (cross-checked with the reference raster position), equals `render_background` of the chip's VRAM and the LCD registers the program stored in WRAM; chip VRAM and WRAM equal the reference's; all four shades appear; a one-pixel corruption is rejected.
- Loader over the shared serial line, answered from the chip pin: PING, HOLD, an 8-byte cartridge RAM WRITE (exactly 8 bus writes) and its READ back, a 16-byte ROM READ equal to the image, RELEASE; bus reads rise by exactly 24.

Adverse check: flipping one bit of the 500th cartridge read on the device
pins stops the run on `chip_matches_reference` (about 501,000 edges after
release), so the lockstep detects a single-bit bus divergence.

Recorded result: PASS in 71 s wall (1,320,453 edges; halt 861,027 edges
after release; 16,689 cartridge reads).

## Limits

Pads are modeled without delay, so pad timing comes only from the flow's
static timing. The chip's SRAM backend is portable here; the lockstep
cannot hold two RAM backends in one simulation, so the
[ASIC backend targets](../memory/DV.md#asic-backend) cover it. No
gate-level or timing-annotated simulation.
