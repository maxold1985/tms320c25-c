#include <system21_c67.h>
#include <system21_math3d.h>
volatile unsigned smoke_result;
int main(void) {
    int vertices[12] = {-50,-50,0,-50,50,0,50,50,0,50,-50,0};
    unsigned faces[5] = {0x8001U,0,1,2,3};
    int m[9];
    int translation[3] = {0,0,200};
    s21_mat_identity(m);
    smoke_result = s21_render_mesh(vertices,4U,faces,1U,m,translation,200,1);
    return 0;
}
