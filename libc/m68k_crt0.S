/* GNU m68k assembler, Motorola 68000 instructions only.
 * Enter in supervisor mode (MAME Lua loader sets SR=0x2700).
 */
    .section .text.startup.entry,"ax",@progbits
    .globl _start
    .extern main
_start:
    move.w  #0x2700,%sr
    lea     __stack_top,%sp
    lea     __bss_start,%a0
    lea     __bss_end,%a1
    moveq   #0,%d0
1:
    cmpa.l  %a1,%a0
    bcc.s   2f
    move.w  %d0,(%a0)+
    bra.s   1b
2:
    jsr     main
    .globl __m68k_halt
__m68k_halt:
    bra.s   __m68k_halt
    .section .note.GNU-stack,"",@progbits
