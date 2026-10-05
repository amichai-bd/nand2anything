; Original bounded system program: touches every Game Boy memory-map region
; class through the CPU bus and leaves an exact WRAM/HRAM signature.
;   $c000  ROM data byte read back after an ignored ROM write
;   $c001  written through its echo alias $e001
;   $c002  echo-written byte read back through the base address
;   $c003  base-written $d123 read back through its echo $f123
;   $c004  absent cartridge RAM reads open bus
;   $c005  unusable window reads open bus
;   $c006  default peripheral port reads open bus
;   $c007  VRAM first byte round trip
;   $c008  VRAM last byte round trip
;   $c009  OAM first byte round trip
;   $c00a  OAM last byte round trip
;   $c00b  IE readback of all eight written bits
;   $c00c  written by the called helper before HALT
;   HRAM   every byte $ff80-$fffe holds (address low byte) XOR $5a
; High-RAM operand bounds the assembler requires for LDH (software facts).
GB_IO_START EQU $ff00
GB_IE_END EQU $ffff
SECTION "code", ROM
start:
    LD SP, $dffe
    LD HL, $c000
    LD A, $55
    LD [rom_byte], A
    LD A, [rom_byte]
    LD [HL+], A
    LD A, $3c
    LD [$e001], A
    LD A, [$c001]
    INC HL
    LD [HL+], A
    LD A, $c3
    LD [$d123], A
    LD A, [$f123]
    LD [HL+], A
    LD A, $12
    LD [$a000], A
    LD A, [$a000]
    LD [HL+], A
    LD A, $34
    LD [$fea0], A
    LD A, [$feff]
    LD [HL+], A
    LD A, $56
    LDH [$ff00], A
    LDH A, [$ff44]
    LD [HL+], A
    LD A, $81
    LD [$8000], A
    LD A, $18
    LD [$9fff], A
    LD A, [$8000]
    LD [HL+], A
    LD A, [$9fff]
    LD [HL+], A
    LD A, $0a
    LD [$fe00], A
    LD A, $9f
    LD [$fe9f], A
    LD A, [$fe00]
    LD [HL+], A
    LD A, [$fe9f]
    LD [HL+], A
    LD C, $80
hram_fill:
    LD A, C
    XOR A, $5a
    LDH [C], A
    INC C
    LD A, C
    CP A, $ff
    JR NZ, hram_fill
    LD A, $e5
    LDH [$ffff], A
    LDH A, [$ffff]
    LD [HL+], A
    CALL finish
    HALT
finish:
    LD A, $6e
    LD [HL+], A
    RET
rom_byte:
    DB $a7
