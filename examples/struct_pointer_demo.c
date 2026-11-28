struct Vec3 {
    int x;
    int y;
    int z;
};

struct Vec3 point;
int result = 0;

int main() {
    int *write_target;
    struct Vec3 local;

    local.x = 7;
    local.y = 11;
    local.z = local.x + local.y;
    point.z = local.z;

    write_target = &result;
    *write_target = point.z;
    return *write_target;
}
