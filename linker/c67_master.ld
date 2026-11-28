/* C67 master. All origins and lengths are DSP WORDS (16 bits).
   Verify these regions are free before loading into MAME. */
ENTRY(_start)
MEMORY {
    PROGRAM (rx) : ORIGIN = 0x8000, LENGTH = 16K
    DATA (rw) : ORIGIN = 0x9000, LENGTH = 0x7000
}
SECTIONS {
    .text : { *(.text) *(.text.*) } > PROGRAM
    .data : { *(.data) *(.rodata) *(.bss) *(COMMON) } > DATA
}
