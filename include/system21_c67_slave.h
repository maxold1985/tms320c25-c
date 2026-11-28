#ifndef C25_SYSTEM21_C67_SLAVE_H
#define C25_SYSTEM21_C67_SLAVE_H
#define S21_SLAVE_PROGRAM_FIRST 0x8000U
#define S21_SLAVE_PROGRAM_LAST 0x8fffU
#define S21_SLAVE_DATA_FIRST 0x0200U
#define S21_SLAVE_DATA_LAST 0x03ffU
unsigned c25_io_read(int port);
unsigned c25_io_write(int port, unsigned value);
#define s21_slave_read() c25_io_read(0)
#define s21_slave_input_count() c25_io_read(2)
#define s21_slave_render_word(value) c25_io_write(0,(value))
#define s21_slave_render_status() c25_io_read(3)
#define s21_slave_role() c25_io_read(15)
int s21_slave_try_read(unsigned *word);
int s21_slave_draw_quad(unsigned color, const int *xyz);
#endif
