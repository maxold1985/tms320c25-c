/* One-shot cube geometry producer for the C67 direct IDC channel.
 * The slave must be loaded before starting this program.
 * 0xf000 is reserved by the default system21.ld.
 */
#include <system21_c67.h>
#include <system21_math3d.h>
#ifdef S21_HOST_BOOT
#include <system21_host_boot.h>
#endif

volatile unsigned smoke_result;
int main(void) {
    int vertices[24] = {
        -40,-40,-40, 40,-40,-40, 40,40,-40, -40,40,-40,
        -40,-40,40,  40,-40,40,  40,40,40,  -40,40,40
    };
    unsigned faces[30] = {
        0x8001U,0,3,2,1,
        0x8002U,4,5,6,7,
        0x8003U,0,4,7,3,
        0x8004U,1,2,6,5,
        0x8005U,0,1,5,4,
        0x8006U,3,7,6,2
    };
    /* Fixed oblique view: approximately 30 degrees yaw, 20 pitch. */
    int matrix[9] = {14189,0,8192,2802,15396,-4853,-7698,5604,13333};
    int translation[3] = {0,0,220};
    int v[3];
    unsigned payload[55];
    int i = 0;
    #ifdef S21_HOST_BOOT
    int tries = 30000;
    while (s21_shared_read(S21_HOST_DSP_WORD) != S21_HOST_GO) {
        tries -= 1;
        if (tries == 0) return 10;
    }
    #endif
    payload[0] = 0xc067U;
    while (i < 8) {
        s21_transform(v,matrix,vertices+i*3,translation);
        payload[1+i*3] = (unsigned)v[0];
        payload[2+i*3] = (unsigned)v[1];
        payload[3+i*3] = (unsigned)v[2];
        i += 1;
    }
    i = 0;
    while (i < 30) {
        payload[25+i] = faces[i];
        i += 1;
    }
    if (!s21_send_packet(0xf000U,payload,55U)) return 1;
    smoke_result = 55U;
    return 0;
}
