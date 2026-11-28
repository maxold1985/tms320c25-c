#include "system21_c67.h"
#include "system21_math3d.h"

/* faces = [color, i0, i1, i2, i3] per quad.
   Counts are bounded so 16-bit indexing cannot wrap. Return drawn count,
   or -1 on invalid counts, index or color. Caller owns input/output FIFO. */
int s21_render_mesh(const int *vertices, unsigned vertex_count,
                    const unsigned *faces, unsigned face_count,
                    const int *matrix, const int *translation, int focal, int near_z) {
    int raw[12];
    int projected[12];
    unsigned f = 0U;
    unsigned j;
    unsigned idx;
    unsigned color;
    int drawn = 0;
    if (vertex_count == 0U || vertex_count > 1024U || face_count > 1024U) return -1;
    /* Validate entire index list before issuing device writes. */
    while (f < face_count) {
        if ((faces[f*5U] & 0x8000U) == 0U) return -1;
        j = 0U;
        while (j < 4U) {
            if (faces[f*5U+j+1U] >= vertex_count) return -1;
            j += 1U;
        }
        f += 1U;
    }
    f = 0U;
    while (f < face_count) {
        color = faces[f*5U];
        j = 0U;
        while (j < 4U) {
            idx = faces[f*5U+j+1U]*3U;
            raw[j*3U] = vertices[idx];
            raw[j*3U+1U] = vertices[idx+1U];
            raw[j*3U+2U] = vertices[idx+2U];
            j += 1U;
        }
        if (s21_project_quad(projected, raw, matrix, translation, focal, near_z)) {
            if (!s21_draw_quad(color, projected)) return drawn;
            drawn += 1;
        }
        f += 1U;
    }
    return drawn;
}
