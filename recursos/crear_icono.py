"""Genera recursos/icono.ico (aro carmesí con un trazo blanco, como el logo de Iconestudio) sin Pillow."""
import math
import struct
import zlib
from pathlib import Path

FONDO, ACENTO, BLANCO = (33, 33, 40), (224, 1, 77), (242, 242, 245)


def pixel(x, y, n):
    """Color RGBA con suavizado (4x4 muestras por píxel)."""
    acc = [0, 0, 0, 0]
    for sx in range(4):
        for sy in range(4):
            u, v = (x + (sx + .5) / 4) / n, (y + (sy + .5) / 4) / n
            d = math.hypot(u - .5, v - .5)
            col = None
            if d <= .48:
                col = FONDO
            if .38 <= d <= .48:
                col = ACENTO
            # trazo diagonal (de arriba-izquierda a abajo-derecha)
            t = max(0, min(1, ((u - .3) + (v - .3)) / .8))
            dx, dy = u - (.3 + .4 * t), v - (.3 + .4 * t)
            if math.hypot(dx, dy) <= .065 and d < .4:
                col = ACENTO if t > .8 else BLANCO
            if col:
                acc[0] += col[0]; acc[1] += col[1]; acc[2] += col[2]; acc[3] += 255
    m = acc[3] / 255 or 1
    return (round(acc[0] / m), round(acc[1] / m), round(acc[2] / m), round(acc[3] / 16))


def png(n):
    filas = b"".join(b"\0" + bytes(c for x in range(n) for c in pixel(x, y, n)) for y in range(n))
    trozo = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    return (b"\x89PNG\r\n\x1a\n" + trozo(b"IHDR", struct.pack(">IIBBBBB", n, n, 8, 6, 0, 0, 0))
            + trozo(b"IDAT", zlib.compress(filas, 9)) + trozo(b"IEND", b""))


tamanos = [16, 24, 32, 48, 64, 128, 256]
imgs = [png(n) for n in tamanos]
cab = struct.pack("<HHH", 0, 1, len(imgs))
pos = 6 + 16 * len(imgs)
dirs = b""
for n, im in zip(tamanos, imgs):
    dirs += struct.pack("<BBBBHHII", n % 256, n % 256, 0, 0, 1, 32, len(im), pos)
    pos += len(im)
salida = Path(__file__).with_name("icono.ico")
salida.write_bytes(cab + dirs + b"".join(imgs))
Path(__file__).with_name("icono.png").write_bytes(imgs[-2])
print(salida)
