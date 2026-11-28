#include "system21_math3d.h"

int s21_sat16(long value) {
    if (value > 32767L) return 32767;
    if (value < -32768L) return -32768;
    return (int)value;
}

void s21_mat_identity(int *m) {
    int i = 0;
    while (i < 9) {
        m[i] = 0;
        i += 1;
    }
    m[0] = S21_ROT_ONE;
    m[4] = S21_ROT_ONE;
    m[8] = S21_ROT_ONE;
}

/* Output may alias v. Translation is applied in integer world units. */
void s21_transform(int *out, const int *m, const int *v, const int *translation) {
    int x = v[0];
    int y = v[1];
    int z = v[2];
    int i = 0;
    long sum;
    while (i < 3) {
        sum = (long)m[i*3] * (long)x;
        sum += (long)m[i*3+1] * (long)y;
        sum += (long)m[i*3+2] * (long)z;
        out[i] = s21_sat16((sum >> 14) + (long)translation[i]);
        i += 1;
    }
}

/* Center-relative coordinates as required by the C67 renderer.
   Positive y points down. Reject points behind the near plane. */
int s21_project(int *out, const int *v, int focal, int near_z) {
    int x = v[0];
    int y = v[1];
    int z = v[2];
    if (near_z <= 0 || focal <= 0 || z < near_z) return 0;
    out[0] = s21_sat16(((long)x * (long)focal) / (long)z);
    out[1] = s21_sat16(((long)y * (long)focal) / (long)z);
    out[2] = z;
    return 1;
}

/* Reject entire quad if any vertex is behind near plane; no clipping. */
int s21_project_quad(int *out, const int *vertices, const int *m,
                     const int *translation, int focal, int near_z) {
    int v[3];
    int i = 0;
    while (i < 4) {
        s21_transform(v, m, vertices+i*3, translation);
        if (!s21_project(out+i*3, v, focal, near_z)) return 0;
        i += 1;
    }
    return 1;
}
