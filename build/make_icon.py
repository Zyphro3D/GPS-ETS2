"""Icône du GPS Zyphro (.ico multi-tailles) : logo Zyphro (carré sombre, Z blanc, bande rouge) et flèche de guidage verte en coin."""
import sys
from PIL import Image, ImageDraw


def draw(s):
    k = s / 256
    im = Image.new('RGBA', (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([0, 0, s - 1, s - 1], radius=int(52 * k), fill=(22, 32, 43, 255))
    z = [(56, 58), (200, 58), (200, 86), (102, 170), (200, 170), (200, 198), (56, 198), (56, 170), (154, 86), (56, 86)]
    d.polygon([(x * k, y * k) for x, y in z], fill=(236, 239, 243, 255))
    d.rectangle([56 * k, 212 * k, 200 * k, 226 * k], fill=(230, 57, 70, 255))  # bande rouge
    # flèche de guidage (façon GPS) en haut à droite, cerclée du fond pour rester lisible sur le Z
    cx, cy, r = 196, 60, 50
    d.ellipse([(cx - r) * k, (cy - r) * k, (cx + r) * k, (cy + r) * k], fill=(22, 32, 43, 255))
    arrow = [(cx, cy - 38), (cx + 28, cy + 30), (cx, cy + 16), (cx - 28, cy + 30)]
    d.polygon([(x * k, y * k) for x, y in arrow], fill=(61, 220, 132, 255))
    return im


big = draw(1024).resize((256, 256), Image.LANCZOS)  # dessin en grand puis réduit : bords lissés
big.save(sys.argv[1], format='ICO', sizes=[(s, s) for s in (16, 20, 24, 32, 40, 48, 64, 128, 256)])
if len(sys.argv) > 2:
    big.save(sys.argv[2], format='PNG')
