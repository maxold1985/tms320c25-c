/* Check the shared DSP RAM window and acknowledge host startup. */
#include "../include/system21_m68k.h"

volatile unsigned short smoke_result;
volatile unsigned short initialized_value = 43;
volatile unsigned short dsp_boot_state;

int main(void) {
    unsigned long timeout = 1000000UL;
    while (S21_MMIO16(S21_HOST_REQUEST) != S21_HOST_MAGIC) {
        if (--timeout == 0UL) {
            dsp_boot_state = 0xffffU;
            return 1;
        }
    }
    /* The master must still be waiting for our acknowledgment. */
    if (S21_DSP_WORD(S21_HOST_DSP_WORD) != 0U) {
        dsp_boot_state = 0xfffeU;
        return 2;
    }
    dsp_boot_state = 1U;
    S21_MMIO16(S21_HOST_ACK) = S21_HOST_ACK_MAGIC;
    smoke_result = initialized_value;
    return 0;
}
