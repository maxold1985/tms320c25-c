#include "system21_c67.h"

/* Point-ROM reads are raw 24-bit words, zero-extended to 32 bits. */
unsigned long s21_point_read(unsigned long index) {
    unsigned low;
    unsigned high;
    c25_io_write(S21_C67_POINT_INDEX, (unsigned)(index >> 16));
    c25_io_write(S21_C67_POINT_INDEX, (unsigned)index);
    low = c25_io_read(S21_C67_POINT_LOW);
    high = c25_io_read(S21_C67_POINT_HIGH);
    return ((unsigned long)(high & 255U) << 16) | (unsigned long)low;
}

/* MAME's C67 master direct-draw FIFO expects 1 color + 12 coordinate words.
   xyz layout: z0,x0,y0,z1,x1,y1,z2,x2,y2,z3,x3,y3.
   Only issue when the caller owns the device and the FIFO is clean. */
int s21_draw_quad(unsigned color, int *xyz) {
    int i = 0;
    if ((color & 0x8000U) == 0U) return 0;
    if (c25_io_read(S21_C67_RENDER_BUSY) != 0U) return 0;
    c25_io_write(S21_C67_DRAW_COMMIT, 0U);
    c25_io_write(S21_C67_DRAW_WORD, color);
    while (i < 12) {
        c25_io_write(S21_C67_DRAW_WORD, (unsigned)xyz[i]);
        i += 1;
    }
    c25_io_write(S21_C67_DRAW_COMMIT, 1U);
    return 1;
}
