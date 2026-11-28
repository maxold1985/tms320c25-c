#ifndef C25_SYSTEM21_C67_H
#define C25_SYSTEM21_C67_H

/* C67 master external word-address maps, as modeled by MAME. */
#define S21_C67_PROGRAM_FIRST 0x8000U
#define S21_C67_PROGRAM_LAST  0xbfffU
#define S21_C67_SHARED_FIRST  0x8000U
#define S21_C67_SHARED_LAST   0xffffU

#define S21_C67_POINT_LOW 0
#define S21_C67_POINT_HIGH 1
#define S21_C67_IDC_SOURCE 2
#define S21_C67_POINT_INDEX 3
#define S21_C67_STATUS 8
#define S21_C67_RENDER_BUSY 9
#define S21_C67_DRAW_COMMIT 11
#define S21_C67_DRAW_WORD 12
#define S21_C67_ROLE 15

unsigned c25_io_read(int port);
unsigned c25_io_write(int port, unsigned value);

/* Addresses are DSP word addresses, not 68000 byte addresses. */
#define s21_shared_read(address) (*(volatile unsigned *)(address))
#define s21_shared_write(address,value) *(volatile unsigned *)(address) = (value)

unsigned long s21_point_read(unsigned long index);
int s21_draw_quad(unsigned color, int *xyz);
/* Caller reserves count+2 words at shared_addr; no concurrent producer.
   Payload <=64 words, direct IDC mode only. */
int s21_send_packet(unsigned shared_addr, const unsigned *payload, unsigned count);
long s21_point_read_signed(unsigned long index);
int s21_render_mesh(const int *vertices, unsigned vertex_count,
                    const unsigned *faces, unsigned face_count,
                    const int *matrix, const int *translation, int focal, int near_z);
#endif
