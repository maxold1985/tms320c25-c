struct Vec3 {
    int x;
    int y;
    int z;
};

struct Node {
    int value;
    struct Node *next;
};

int transform(struct Vec3 *p) {
    return p->x;
}

int main()
{
    struct Vec3 v;
    int value;
    v.x = 1;
    v.y = 2;
    v.z = 3;
    value = transform(&v);

    return 0;
}