#ifndef S21_MATH3D_H
#define S21_MATH3D_H
/* xyz: signed integer units; row-major rotation coefficients Q2.14.
   Matrices must contain coefficients in [-16384,16384]. */
#define S21_ROT_ONE 16384
int s21_sat16(long value);
void s21_mat_identity(int *m);
void s21_transform(int *out, const int *m, const int *v, const int *translation);
int s21_project(int *out, const int *v, int focal, int near_z);
int s21_project_quad(int *out, const int *vertices, const int *m,
                     const int *translation, int focal, int near_z);
#endif
