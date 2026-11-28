/* C67 slave; B0 must already be mapped to data space. */
ENTRY(_start)
MEMORY {
    PROGRAM (rx) : ORIGIN = 0x8000, LENGTH = 4K
    DATA (rw) : ORIGIN = 0x0200, LENGTH = 512
}
SECTIONS {
    .text : { *(.text) } > PROGRAM
    .data : { *(.data) *(.bss) } > DATA
}
