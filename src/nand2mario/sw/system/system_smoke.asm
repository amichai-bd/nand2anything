; Original bounded system program: touches every Game Boy memory-map region
; class through the CPU bus, exercises the interrupt flags and the timer, waits
; in HALT for one timer interrupt and leaves an exact WRAM/HRAM signature.
;   $c000  ROM data byte read back after an ignored ROM write
;   $c001  written through its echo alias $e001
;   $c002  echo-written byte read back through the base address
;   $c003  base-written $d123 read back through its echo $f123
;   $c004  absent cartridge RAM reads open bus
;   $c005  unusable window reads open bus
;   $c006  unclaimed peripheral address $ff7f reads open bus
;   $c007  VRAM first byte round trip
;   $c008  VRAM last byte round trip
;   $c009  OAM first byte round trip
;   $c00a  OAM last byte round trip
;   $c00b  IF after a software write of $1f: all five flags, upper bits high
;   $c00c  IF after a software write of $04: only the timer flag
;   $c00d  IF after a software write of $00
;   $c00e  TAC readback of $03: unused bits high, timer disabled
;   $c00f  TIMA written while the timer is disabled
;   $c010  TMA readback
;   $c011  DIV read a few machine cycles after a DIV write
;   $c012  DIV read about 90 machine cycles after that write
;   $c013  TIMA after the timer interrupt: the reloaded TMA value
;   $c014  IF after the interrupt: the timer flag acknowledged
;   $c015  IE readback of all eight written bits
;   $c016  written by the called helper before HALT
;   $c0f0  timer interrupt count
;   $c0f1  TIMA read inside the handler (reloaded TMA value)
;   $c0f2  IF read inside the handler (timer flag already acknowledged)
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
    LDH A, [$ff7f]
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
; Interrupt flags: software set and clear while IE is zero, so nothing is
; dispatched; the upper three bits always read high.
    LD A, $1f
    LDH [$ff0f], A
    LDH A, [$ff0f]
    LD [HL+], A
    LD A, $04
    LDH [$ff0f], A
    LDH A, [$ff0f]
    LD [HL+], A
    XOR A, A
    LDH [$ff0f], A
    LDH A, [$ff0f]
    LD [HL+], A
; Timer registers while the timer is disabled.
    LD A, $a5
    LDH [$ff06], A
    LD A, $12
    LDH [$ff05], A
    LD A, $03
    LDH [$ff07], A
    LDH A, [$ff07]
    LD [HL+], A
    LDH A, [$ff05]
    LD [HL+], A
    LDH A, [$ff06]
    LD [HL+], A
; DIV: a write zeroes it; it counts up every 64 machine cycles.
    LDH [$ff04], A
    LDH A, [$ff04]
    LD [HL+], A
    LD B, 20
div_wait:
    DEC B
    JR NZ, div_wait
    LDH A, [$ff04]
    LD [HL+], A
; Timer interrupt: TIMA=$fc at 16384 Hz overflows after four increments; the
; handler runs once while the main program sleeps in HALT. TIMA and IF are
; read before the timer is disabled: disabling TAC while the selected divider
; bit is high counts one more falling edge, which is not part of the signature.
    XOR A, A
    LD [timer_count], A
    LD A, $fc
    LDH [$ff05], A
    LD A, $07
    LDH [$ff07], A
    LD A, $04
    LDH [$ffff], A
    EI
    HALT
    DI
    LDH A, [$ff05]
    LD [HL+], A
    LDH A, [$ff0f]
    LD [HL+], A
    XOR A, A
    LDH [$ff07], A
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
timer_handler:
    PUSH AF
    LD A, [timer_count]
    INC A
    LD [timer_count], A
    LDH A, [$ff05]
    LD [timer_tima], A
    LDH A, [$ff0f]
    LD [timer_if], A
    POP AF
    RETI
rom_byte:
    DB $a7
timer_count EQU $c0f0
timer_tima EQU $c0f1
timer_if EQU $c0f2
SECTION "timer_vector", ROM
    JP timer_handler
