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
   xyz layout: x0,y0,z0,x1,y1,z1,x2,y2,z2,x3,y3,z3.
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

long s21_point_read_signed(unsigned long index) {
    unsigned long v = s21_point_read(index);
    if ((v & 0x00800000UL) != 0UL) v = v | 0xff000000UL;
    return (long)v;
}

int s21_send_packet(unsigned shared_addr, const unsigned *payload, unsigned count) {
    unsigned i = 0U;
    volatile unsigned *dst;
    if (count == 0U || count > 64U) return 0;
    if (shared_addr <= 0x8000U) return 0;
    if (shared_addr > 65534U-count) return 0;
    dst = (volatile unsigned *)shared_addr;
    dst[0] = count;
    while (i < count) {
        dst[i+1U] = payload[i];
        i += 1U;
    }
    dst[count+1U] = 0xffffU;
    c25_io_write(S21_C67_IDC_SOURCE, shared_addr & 0x7fffU);
    return 1;
}
