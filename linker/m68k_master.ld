/* Namco System 21 C67 M68000 MASTER - RAM-loaded homebrew.
 * GNU m68k ELF linker; BYTE addresses, not DSP word addresses.
 * Entry is injected by the MAME Lua loader, not a reset vector.
 */
OUTPUT_FORMAT("elf32-m68k")
OUTPUT_ARCH(m68k)
ENTRY(_start)

MEMORY {
    RAM (rwx) : ORIGIN = 0x100000, LENGTH = 64K
}

__stack_size = 4 * 1024;
__stack_top = ORIGIN(RAM) + LENGTH(RAM);
__stack_bottom = __stack_top - __stack_size;

/* Shared board windows: addresses only, never allocated into the binary. */
PROVIDE(__dsp_shared = 0x200000);
PROVIDE(__cpu_shared = 0x900000);
PROVIDE(__palette = 0x740000);
PROVIDE(__palette_ext = 0x750000);
PROVIDE(__video_enable = 0x760000);

SECTIONS {
    .text ORIGIN(RAM) : {
        __image_start = .;
        KEEP(*(.text.startup.entry))
        *(.text .text.*)
        . = ALIGN(2);
    } > RAM

    .rodata : {
        *(.rodata .rodata.*)
        . = ALIGN(2);
    } > RAM

    .data : {
        __data_start = .;
        *(.data .data.*)
        . = ALIGN(2);
        __data_end = .;
        __image_end = .;
    } > RAM

    .bss (NOLOAD) : {
        . = ALIGN(2);
        __bss_start = .;
        *(.bss .bss.*)
        *(COMMON)
        . = ALIGN(2);
        __bss_end = .;
    } > RAM

    __heap_start = __bss_end;
    __heap_end = __stack_bottom;

    /DISCARD/ : {
        *(.comment .note.GNU-stack .eh_frame .eh_frame.*)
    }
}

ASSERT(DEFINED(_start), "M68000 entry _start is missing");
ASSERT(_start == ORIGIN(RAM), "_start must be first in the RAM image");
ASSERT(__bss_end <= __stack_bottom, "M68000 RAM overflow: code/data/BSS collide with stack");
ASSERT((__image_end - __image_start) % 2 == 0, "RAM image must contain whole 16-bit words");
