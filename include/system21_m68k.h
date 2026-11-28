#ifndef SYSTEM21_M68K_H
#define SYSTEM21_M68K_H

/* Namco System 21 C67, 68000 byte addresses.
 * Native C148 control and shared RAM mapping, no guessed upload protocol.
 */
#define S21_CPU_SHARED_BASE 0x900000UL
#define S21_DSP_SHARED_BASE 0x200000UL
#define S21_C148_SUB_RESET  0x1e4000UL
#define S21_DSP_WORD_FIRST  0x8000U
#define S21_DSP_WORD_LAST   0xffffU

/* Homebrew-only mailbox, not a hardware register. Reserve the last
 * sixteen DSP words and two words of CPU shared RAM in the loader.
 * CPU byte address = 0x200000 + 2*(DSP word address - 0x8000).
 */
#define S21_HOST_DSP_WORD   0xfff0U
#define S21_HOST_REQUEST    0x90fff0UL
#define S21_HOST_ACK        0x90fff2UL
#define S21_HOST_MAGIC      0x5321U
#define S21_HOST_ACK_MAGIC  0x6800U
#define S21_HOST_GO         0xc067U

#define S21_MMIO16(addr) (*(volatile unsigned short *)(addr))
#define S21_DSP_WORD(addr) S21_MMIO16(S21_DSP_SHARED_BASE + 2UL*((unsigned long)(addr)-S21_DSP_WORD_FIRST))

/* Master CPU only. Asserting reset also resets slave 68000 and MCU.
 * This destroys their current execution context. Not called in warm mode.
 */
static inline void s21_subcpu_reset(int asserted) {
    S21_MMIO16(S21_C148_SUB_RESET) = asserted ? 0U : 1U;
}
#endif
