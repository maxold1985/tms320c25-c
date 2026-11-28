typedef int uint16_t;
typedef int int16_t;

struct RenderPoly {
    int zcode_lo;
    int zcode_hi;
    int color;
    int flags;

    int u0; int v0; int sx0; int sy0; int i0; int zpos0;
    int u1; int v1; int sx1; int sy1; int i1; int zpos1;
    int u2; int v2; int sx2; int sy2; int i2; int zpos2;
    int u3; int v3; int sx3; int sy3; int i3; int zpos3;
};

struct RenderPoly poly;

int main() {
    poly.zcode_lo = 0x03A2;
    poly.zcode_hi = 0x0001;
    poly.color    = 0xBD00;
    poly.flags    = 0x13A2;

    poly.u0 = 0x0100;
    poly.v0 = 0x009C;
    poly.sx0 = 0x0072;
    poly.sy0 = 0xF307;
    poly.i0 = 0x602B;
    poly.zpos0 = 0x9F28;

    poly.u1 = 0x00BF;
    poly.v1 = 0x0060;
    poly.sx1 = 0x0040;
    poly.sy1 = 0xF3EC;
    poly.i1 = 0x602B;
    poly.zpos1 = 0xAD48;

    poly.u2 = 0x00FB;
    poly.v2 = 0x00CA;
    poly.sx2 = 0x0075;
    poly.sy2 = 0xF205;
    poly.i2 = 0x602B;
    poly.zpos2 = 0x93E8;

    poly.u3 = 0x00FB;
    poly.v3 = 0x00CA;
    poly.sx3 = 0x0075;
    poly.sy3 = 0xF205;
    poly.i3 = 0x602B;
    poly.zpos3 = 0x93E8;

    return 0;
}