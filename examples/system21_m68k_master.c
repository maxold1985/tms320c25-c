/* Cooperative C67 startup for a RAM-injected homebrew session.
 * Lua must load the DSP images and clear the mailbox before execution.
 * Do not reset the already-loaded sub-CPUs in this warm-start path.
 */
#include "../include/system21_m68k.h"

volatile unsigned short smoke_result;
volatile unsigned short initialized_value = 42;
volatile unsigned short dsp_boot_state;

int main(void) {
    unsigned long timeout = 1000000UL;
    S21_DSP_WORD(S21_HOST_DSP_WORD) = 0U;
    S21_MMIO16(S21_HOST_REQUEST) = S21_HOST_MAGIC;
    dsp_boot_state = 1U; /* request published */

    while (S21_MMIO16(S21_HOST_ACK) != S21_HOST_ACK_MAGIC) {
        if (--timeout == 0UL) {
            dsp_boot_state = 0xffffU;
            return 1;
        }
    }

    /* Master DSP may start producing IDC geometry only after both
     * 68000 programs have checked the shared memory mapping. */
    S21_DSP_WORD(S21_HOST_DSP_WORD) = S21_HOST_GO;
    dsp_boot_state = 2U;
    smoke_result = initialized_value;
    return 0;
}
