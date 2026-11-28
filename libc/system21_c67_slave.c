#include "system21_c67_slave.h"

/* The caller owns the FIFO and handles retry/partial packets. */
int s21_slave_try_read(unsigned *word) {
    if (s21_slave_input_count() == 0U) return 0;
    *word = s21_slave_read();
    return 1;
}

int s21_slave_draw_quad(unsigned color, const int *xyz) {
    int i = 0;
    if ((color & 0x8000U) == 0U) return 0;
    if (s21_slave_render_status() != 0U) return 0;
    s21_slave_render_word(13U);
    s21_slave_render_word(color);
    while (i < 12) {
        s21_slave_render_word((unsigned)xyz[i]);
        i += 1;
    }
    return 1;
}
