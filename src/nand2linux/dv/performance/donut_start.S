.section .text.start
.global _start
_start:
  lui sp, 0x20
  addi sp, sp, -256
  call bench
1: j 1b
