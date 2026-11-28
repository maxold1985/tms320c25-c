/* Namco System 21 C67 master - default homebrew linker layout.
 * Harvard architecture: all addresses and sizes are 16-bit words.
 * These are mapped windows, not a guarantee of unused firmware RAM.
 * Reserve the final 0x1000 words of shared RAM for external buffers.
 */
ENTRY(_start)

MEMORY {
    PROGRAM (rx) : ORIGIN = 0x8000, LENGTH = 16K
    DATA (rw) : ORIGIN = 0x9000, LENGTH = 0x6000
    SHARED_BUFFER (rw) : ORIGIN = 0xF000, LENGTH = 4K
}

SECTIONS {
    .text ALIGN(128) : {
        *(.text)
        *(.text.*)
    } > PROGRAM

    .data ALIGN(128) : {
        *(.data)
        *(.data.*)
        *(.rodata)
        *(.bss)
        *(COMMON)
    } > DATA
}

PROVIDE(__program_start = ADDR(.text));
PROVIDE(__data_start = ADDR(.data));
PROVIDE(__program_limit = ORIGIN(PROGRAM) + LENGTH(PROGRAM) - 1);
PROVIDE(__data_limit = ORIGIN(DATA) + LENGTH(DATA) - 1);

ASSERT(SIZEOF(.text) <= LENGTH(PROGRAM), "C67 program memory overflow");
ASSERT(ADDR(.data) + SIZEOF(.data) <= ORIGIN(DATA) + LENGTH(DATA), "C67 data memory overflow");
ASSERT(ORIGIN(DATA) + LENGTH(DATA) <= ORIGIN(SHARED_BUFFER), "data overlaps reserved shared buffer");
