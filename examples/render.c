//#include <stdint.h>
//typedef int uint16_t;
//typedef int int16_t;

typedef struct {
    uint16_t u, v;
    uint16_t sx, sy;
    uint16_t i;
    uint16_t zpos;
} RenderVertex;

typedef struct {
    uint16_t zcode_lo;
    uint16_t zcode_hi;
    uint16_t color;
    uint16_t flags;
    RenderVertex vertex[4];
} RenderPoly;

volatile uint16_t PA8  = 0x0008;
volatile uint16_t PAF  = 0x000F;
volatile uint16_t PAC  = 0x000C;

int send_poly(void) {
    int count = sizeof(RenderPoly) / sizeof(uint16_t);
    int n;

    PA8 = 0x10;

    while ((PA8 & 0x0001) != 0) {
        /* wait busy clear */
    }

    PA8 = 0x11;

    PAF = 0x10;
    for (n = 0; n < count; n += 1) {
        PAC = poly[n];
    }

    PAF = 0x11;
    return 0;
}

uint16_t poly[28] = {
    0x03A2,
    0x0001,
    0xBD00,
    0x13A2,
    0x0100, 0x009C, 0x0072, 0xF307, 0x602B, 0x9F28,
    0x00BF, 0x0060, 0x0040, 0xF3EC, 0x602B, 0xAD48,
    0x00FB, 0x00CA, 0x0075, 0xF205, 0x602B, 0x93E8,
    0x00FB, 0x00CA, 0x0075, 0xF205, 0x602B, 0x93E8
};

int main(void) 
{
    send_poly();

    while (1) {
    }

    return 0;
}
