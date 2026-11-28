typedef int u8;
typedef int u16;

u8 sample_texture(
    u16 *tilemap,
    u8  *tileattr,
    u8  *tiledata,
    u8  *ayx_to_pixel,
    int to,
    int tx,
    int ty
)
{
    int tile_id = tilemap[to];
    int attr    = tileattr[to];

    int local = ((ty & 15) << 4) | (tx & 15);

    int pixel_index = ayx_to_pixel[(attr << 8) | local];

    return tiledata[(tile_id << 8) | pixel_index];
}
