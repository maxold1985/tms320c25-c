/* One-shot C67 cube consumer. Fits the 4K-word slave program window.
 * Packet: count=55, magic=0xc067, eight camera-space XYZ triples,
 * six faces [color,i0,i1,i2,i3]. No shared-data access on slave.
 */
#include <system21_c67_slave.h>

volatile unsigned smoke_result;

/* A bounded poll; no assumption that port 2 returns the total queue size. */
int cube_read(unsigned *word) {
    int tries = 20000;
    while (tries > 0) {
        if (s21_slave_try_read(word)) return 1;
        tries -= 1;
    }
    return 0;
}

/* All validated components satisfy abs(x,y)<=120, 64<=z<=512.
 * A focal length of 128 keeps the signed 16-bit product in range.
 */
int cube_project(int coord, int depth) {
    return (coord * 128) / depth;
}

int main(void) {
    unsigned count;
    unsigned word;
    unsigned payload[55];
    int projected[24];
    int quad[12];
    int i = 0;
    int f = 0;
    int j;
    int idx;
    int x;
    int y;
    int z;
    smoke_result = 0U;
    if (!cube_read(&count)) return 1;
    if (count != 55U) return 2;
    while (i < 55) {
        if (!cube_read(&word)) return 3;
        payload[i] = word;
        i += 1;
    }
    if (payload[0] != 0xc067U) return 4;
    i = 0;
    while (i < 24) {
        x = (int)payload[i+1];
        y = (int)payload[i+2];
        z = (int)payload[i+3];
        if (x < -120 || x > 120 || y < -120 || y > 120) return 5;
        if (z < 64 || z > 512) return 6;
        projected[i] = cube_project(x,z);
        projected[i+1] = cube_project(y,z);
        projected[i+2] = z;
        i += 3;
    }
    /* Validate every face before starting the renderer. */
    while (f < 30) {
        if ((payload[25+f] & 0x8000U) == 0U) return 7;
        j = 0;
        while (j < 4) {
            if (payload[26+f+j] >= 8U) return 8;
            j += 1;
        }
        f += 5;
    }
    f = 0;
    while (f < 30) {
        j = 0;
        while (j < 4) {
            idx = (int)payload[26+f+j]*3;
            quad[j*3] = projected[idx];
            quad[j*3+1] = projected[idx+1];
            quad[j*3+2] = projected[idx+2];
            j += 1;
        }
        if (!s21_slave_draw_quad(payload[25+f],quad)) return 9;
        smoke_result += 1U;
        f += 5;
    }
    return 0;
}
