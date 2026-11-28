# png_to_namco22_tiles.py
from PIL import Image
import argparse
from pathlib import Path
from typing import Optional


def rgb_to_rgb555le(r: int, g: int, b: int) -> bytes:
    value = ((r >> 3) << 0) | ((g >> 3) << 5) | ((b >> 3) << 10)
    return bytes([value & 0xFF, (value >> 8) & 0xFF])


def rgb_to_bgr555le(r: int, g: int, b: int) -> bytes:
    value = ((b >> 3) << 0) | ((g >> 3) << 5) | ((r >> 3) << 10)
    return bytes([value & 0xFF, (value >> 8) & 0xFF])


def make_indexed_image(
    input_png: str,
    transparent_index: int,
    alpha_threshold: int,
    max_colors: int,
) -> Image.Image:
    src = Image.open(input_png)

    if src.mode in ("RGBA", "LA") or "transparency" in src.info:
        rgba = src.convert("RGBA")
        rgb = rgba.convert("RGB")

        # Reserva 1 cor para transparência.
        usable_colors = max(1, min(255, max_colors - 1))

        q = rgb.quantize(colors=usable_colors, method=Image.Quantize.MEDIANCUT)
        qpal = q.getpalette() or []

        out = Image.new("P", rgba.size)
        out_pixels = []

        alpha = rgba.getchannel("A")

        for y in range(rgba.height):
            for x in range(rgba.width):
                a = alpha.getpixel((x, y))

                if a < alpha_threshold:
                    out_pixels.append(transparent_index & 0xFF)
                else:
                    qi = q.getpixel((x, y)) & 0xFF

                    # Desloca índices para não bater com transparent_index.
                    if qi >= transparent_index:
                        qi += 1

                    out_pixels.append(qi & 0xFF)

        out.putdata(out_pixels)

        pal = [0] * (256 * 3)

        # Cor transparente = preto.
        pal[transparent_index * 3 + 0] = 0
        pal[transparent_index * 3 + 1] = 0
        pal[transparent_index * 3 + 2] = 0

        for qi in range(usable_colors):
            dst = qi
            if dst >= transparent_index:
                dst += 1

            if dst >= 256:
                continue

            r = qpal[qi * 3 + 0] if qi * 3 + 0 < len(qpal) else 0
            g = qpal[qi * 3 + 1] if qi * 3 + 1 < len(qpal) else 0
            b = qpal[qi * 3 + 2] if qi * 3 + 2 < len(qpal) else 0

            pal[dst * 3 + 0] = r
            pal[dst * 3 + 1] = g
            pal[dst * 3 + 2] = b

        out.putpalette(pal)
        out.info["transparency"] = transparent_index & 0xFF
        return out

    return src.convert("RGB").quantize(
        colors=max_colors,
        method=Image.Quantize.MEDIANCUT,
    )


def export_palette(img: Image.Image, output: str, fmt: str):
    pal = img.getpalette() or []
    pal = pal + [0] * ((256 * 3) - len(pal))

    data = bytearray()

    for i in range(256):
        r = pal[i * 3 + 0]
        g = pal[i * 3 + 1]
        b = pal[i * 3 + 2]

        if fmt == "rgb888":
            data.extend([r, g, b])
        elif fmt == "rgb555le":
            data.extend(rgb_to_rgb555le(r, g, b))
        elif fmt == "bgr555le":
            data.extend(rgb_to_bgr555le(r, g, b))
        else:
            raise ValueError(f"Formato de paleta inválido: {fmt}")

    Path(output).write_bytes(data)
    print(f"PAL salvo: {output} ({len(data)} bytes, {fmt})")


def export_chr(
    img: Image.Image,
    output: str,
    tile_w: int,
    tile_h: int,
    cols: int,
    count: int,
):
    tiledata = bytearray()

    for i in range(count):
        tile_x = (i % cols) * tile_w
        tile_y = (i // cols) * tile_h

        for y in range(tile_h):
            for x in range(tile_w):
                px = img.getpixel((tile_x + x, tile_y + y)) & 0xFF
                tiledata.append(px)

    Path(output).write_bytes(tiledata)
    print(f"CHR salvo: {output} ({len(tiledata)} bytes)")


def export_map(output: str, count: int, tile_base: int):
    data = bytearray()

    for i in range(count):
        tile_id = tile_base + i

        # tilemap 16-bit little-endian
        data.append(tile_id & 0xFF)
        data.append((tile_id >> 8) & 0xFF)

    Path(output).write_bytes(data)
    print(f"MAP salvo: {output} ({len(data)} bytes)")


def export_attr(output: str, count: int, attr_value: int):
    data = bytearray()

    for _ in range(count):
        data.append(attr_value & 0xFF)

    Path(output).write_bytes(data)
    print(f"ATTR salvo: {output} ({len(data)} bytes)")


def export_charmap(
    output: str,
    count: int,
    tile_base: int,
    start_char: str,
    fmt: str,
):
    start = ord(start_char)

    if fmt == "u8":
        data = bytearray([0xFF] * 256)

        for i in range(count):
            code = start + i
            tile_id = tile_base + i

            if code < 256:
                data[code] = tile_id & 0xFF

    elif fmt == "u16le":
        data = bytearray([0xFF, 0xFF] * 256)

        for i in range(count):
            code = start + i
            tile_id = tile_base + i

            if code < 256:
                data[code * 2 + 0] = tile_id & 0xFF
                data[code * 2 + 1] = (tile_id >> 8) & 0xFF

    else:
        raise ValueError(f"Formato de charmap inválido: {fmt}")

    Path(output).write_bytes(data)
    print(f"CHARMAP salvo: {output} ({len(data)} bytes, {fmt})")


def export_c_header(
    output: str,
    chr_path: Optional[str],
    pal_path: Optional[str],
    map_path: Optional[str],
    attr_path: Optional[str],
    charmap_path: Optional[str],
):
    def array_text(name: str, path: str) -> str:
        data = Path(path).read_bytes()
        lines = []
        lines.append(f"const unsigned char {name}[] = {{")

        for i in range(0, len(data), 16):
            chunk = data[i:i + 16]
            values = ", ".join(f"0x{b:02X}" for b in chunk)
            lines.append(f"    {values},")

        lines.append("};")
        lines.append(f"const unsigned int {name}_size = {len(data)};")
        lines.append("")
        return "\n".join(lines)

    text = []
    text.append("#pragma once")
    text.append("")

    if chr_path:
        text.append(array_text("font_chr", chr_path))

    if pal_path:
        text.append(array_text("font_pal", pal_path))

    if map_path:
        text.append(array_text("font_map", map_path))

    if attr_path:
        text.append(array_text("font_attr", attr_path))

    if charmap_path:
        text.append(array_text("font_charmap", charmap_path))

    Path(output).write_text("\n".join(text), encoding="utf-8")
    print(f"Header C salvo: {output}")


def main():
    parser = argparse.ArgumentParser(
        description="Converte PNG de fonte/tile sheet para CHR/PAL/MAP/ATTR/CHARMAP estilo Namco System 22."
    )

    parser.add_argument("input", help="PNG de entrada. Ex: fonte_16x16.png")

    parser.add_argument("--chr-out", default="font.chr", help="Saída CHR/tiledata.")
    parser.add_argument("--pal-out", default="font.pal", help="Saída da paleta.")
    parser.add_argument("--map-out", default="font.map", help="Saída tilemap.")
    parser.add_argument("--attr-out", default="font.attr", help="Saída tileattr.")
    parser.add_argument("--charmap-out", default="font.charmap", help="Saída tabela ASCII->tile.")
    parser.add_argument("--c-header-out", default=None, help="Opcional: gera header C com arrays.")

    parser.add_argument("--tile-w", type=int, default=16)
    parser.add_argument("--tile-h", type=int, default=16)
    parser.add_argument("--cols", type=int, default=8)
    parser.add_argument("--count", type=int, default=26)

    parser.add_argument("--tile-base", type=int, default=0)
    parser.add_argument("--attr", type=int, default=0)

    parser.add_argument("--start-char", default="A", help="Primeiro caractere da tabela. Default: A")
    parser.add_argument("--charmap-format", choices=["u8", "u16le"], default="u16le")

    parser.add_argument("--transparent-index", type=int, default=0)
    parser.add_argument("--alpha-threshold", type=int, default=128)

    parser.add_argument("--max-colors", type=int, default=256)
    parser.add_argument("--pal-format", choices=["rgb888", "rgb555le", "bgr555le"], default="rgb555le")

    parser.add_argument("--no-chr", action="store_true")
    parser.add_argument("--no-pal", action="store_true")
    parser.add_argument("--no-map", action="store_true")
    parser.add_argument("--no-attr", action="store_true")
    parser.add_argument("--no-charmap", action="store_true")

    args = parser.parse_args()

    img = make_indexed_image(
        input_png=args.input,
        transparent_index=args.transparent_index,
        alpha_threshold=args.alpha_threshold,
        max_colors=args.max_colors,
    )

    needed_w = args.cols * args.tile_w
    needed_h = ((args.count + args.cols - 1) // args.cols) * args.tile_h

    if img.width < needed_w or img.height < needed_h:
        raise ValueError(
            f"Imagem pequena demais. Precisa pelo menos {needed_w}x{needed_h}, "
            f"mas recebeu {img.width}x{img.height}."
        )

    chr_path = None
    pal_path = None
    map_path = None
    attr_path = None
    charmap_path = None

    if not args.no_chr:
        export_chr(
            img=img,
            output=args.chr_out,
            tile_w=args.tile_w,
            tile_h=args.tile_h,
            cols=args.cols,
            count=args.count,
        )
        chr_path = args.chr_out

    if not args.no_pal:
        export_palette(
            img=img,
            output=args.pal_out,
            fmt=args.pal_format,
        )
        pal_path = args.pal_out

    if not args.no_map:
        export_map(
            output=args.map_out,
            count=args.count,
            tile_base=args.tile_base,
        )
        map_path = args.map_out

    if not args.no_attr:
        export_attr(
            output=args.attr_out,
            count=args.count,
            attr_value=args.attr,
        )
        attr_path = args.attr_out

    if not args.no_charmap:
        export_charmap(
            output=args.charmap_out,
            count=args.count,
            tile_base=args.tile_base,
            start_char=args.start_char,
            fmt=args.charmap_format,
        )
        charmap_path = args.charmap_out

    if args.c_header_out:
        export_c_header(
            output=args.c_header_out,
            chr_path=chr_path,
            pal_path=pal_path,
            map_path=map_path,
            attr_path=attr_path,
            charmap_path=charmap_path,
        )


if __name__ == "__main__":
    main()