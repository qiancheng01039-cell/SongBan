"""Raster artwork for SongBan. Coordinates are in a 1024 px square."""
from pathlib import Path
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps
import math
import shutil

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "build"
S = 2
SIDE = 1024 * S
TILE = (SIDE, SIDE)


def curve(start, *segments):
    points = [start]
    for x1, y1, x2, y2, x3, y3 in segments:
        x0, y0 = points[-1]
        for n in range(1, 65):
            t = n / 64
            u = 1 - t
            points.append((u**3*x0 + 3*u*u*t*x1 + 3*u*t*t*x2 + t**3*x3,
                           u**3*y0 + 3*u*u*t*y1 + 3*u*t*t*y2 + t**3*y3))
    return points


def polygon(points):
    matte = Image.new("L", TILE)
    ImageDraw.Draw(matte).polygon([(round(x*S), round(y*S)) for x, y in points], fill=255)
    return matte


def oval(cx, cy, rx, ry):
    matte = Image.new("L", TILE)
    ImageDraw.Draw(matte).ellipse(tuple(round(v*S) for v in (cx-rx, cy-ry, cx+rx, cy+ry)), fill=255)
    return matte


def paint(surface, mask, top, bottom=None):
    if bottom:
        box = mask.getbbox()
        ramp = Image.linear_gradient("L").resize((box[2]-box[0], box[3]-box[1]))
        layer = ImageOps.colorize(ramp, top, bottom).convert("RGBA")
        layer.putalpha(mask.crop(box))
        surface.alpha_composite(layer, dest=box[:2])
    else:
        surface.paste(top, mask=mask)


def shade(surface, mask, color, blur, dy, opacity):
    shifted = Image.new("L", TILE)
    shifted.paste(mask, (0, int(dy*S)))
    alpha = shifted.filter(ImageFilter.GaussianBlur(blur*S)).point(lambda a: a*opacity)
    surface.paste(color, mask=alpha)


def build_icon():
    art = Image.new("RGBA", TILE)
    # Continuous corners on the jade tile.
    def rounded(v):
        return math.copysign(abs(v)**0.48, v)
    tile = polygon([(512+504*rounded(math.cos(t/1024*math.tau)),
                     512+504*rounded(math.sin(t/1024*math.tau))) for t in range(1024)])
    paint(art, tile, "#26ceb0", "#035854")
    shade(art, oval(230, 88, 413, 308), "#89ffd5", 160, 0, .60)
    shade(art, oval(873, 680, 235, 328), "#00a484", 178, 0, .72)
    rim = ImageChops.subtract(tile, tile.filter(ImageFilter.MinFilter(15)))
    art.paste("#a9ffe3", mask=rim.point(lambda a: a*.25))
    shade(art, oval(512, 839, 279, 43), "#003531", 33, 24, .72)

    # Two rounded pine shoots grow out of the crown.
    sprig = polygon(curve((506, 322),
        (426, 333, 312, 272, 325, 188), (329, 157, 384, 166, 426, 181),
        (485, 205, 523, 256, 506, 322)))
    shoot = polygon(curve((493, 311),
        (483, 201, 563, 124, 690, 125), (730, 125, 705, 202, 673, 244),
        (632, 298, 569, 326, 493, 311)))
    shade(art, ImageChops.lighter(sprig, shoot), "#005e45", 12, 11, .45)
    paint(art, sprig, "#e7ff9c", "#77d952")
    paint(art, shoot, "#f2ffa7", "#9fe358")
    paint(art, polygon(curve((501,310),(529,252,585,208,656,174),
                            (606,224,583,257,575,302),(557,314,516,323,501,310))),
          "#bcf254", "#66c661")

    # Rounded pinecone body with a small crown of overlapping scales.
    shell = polygon(curve((512, 270),
        (640, 270, 739, 352, 788, 441), (844, 544, 882, 624, 850, 713),
        (813, 822, 676, 873, 512, 873), (348, 873, 211, 822, 174, 713),
        (142, 624, 180, 544, 236, 441), (285, 352, 384, 270, 512, 270)))
    shade(art, shell, "#003535", 16, 23, .55)
    paint(art, shell, "#fcfff4", "#98e7c9")
    face = polygon(curve((512, 359),
        (711, 359, 822, 478, 823, 605), (823, 753, 706, 789, 512, 789),
        (318, 789, 201, 753, 201, 605), (202, 478, 313, 359, 512, 359)))
    paint(art, face, "#fffef5", "#ebfff5")
    crown = polygon(curve((512, 265),
        (667, 265, 767, 378, 793, 466), (737, 484, 680, 457, 647, 408),
        (615, 454, 557, 489, 512, 491), (467, 489, 409, 454, 377, 408),
        (344, 457, 287, 484, 231, 466), (257, 378, 357, 265, 512, 265)))
    shade(art, crown, "#228e68", 14, 10, .22)
    paint(art, crown, "#f2ffc5", "#9bedbc")
    scale = polygon(curve((512, 266), (566, 266, 629, 317, 647, 407),
        (607, 457, 555, 488, 512, 491), (469, 488, 417, 457, 377, 407),
        (395, 317, 458, 266, 512, 266)))
    paint(art, scale, "#feffe3", "#bef6bb")
    for x in (367, 657):
        paint(art, oval(x, 566, 35, 49), "#153640", "#08625a")
        paint(art, oval(x-9, 547, 10, 11), "#ffffff")
    for x in (297,727):
        shade(art, oval(x, 638, 41, 19), "#ff957f", 9, 0, .51)
    smile = curve((471,593),(485,629,539,629,553,593))
    pen = ImageDraw.Draw(art)
    pen.line([(int(x*S),int(y*S)) for x,y in smile], fill="#104842", width=19*S, joint="curve")
    for x in (471,553):
        paint(art, oval(x,593,9.5,9.5), "#104842")

    heart = polygon(curve((512, 701), (440, 614, 327, 695, 393, 784),
        (425, 828, 478, 861, 499, 872), (508, 877, 516, 877, 525, 872),
        (546, 861, 599, 828, 631, 784), (697, 695, 584, 614, 512, 701)))
    shade(art, heart, "#764031", 12, 12, .30)
    paint(art, heart, "#ff9b74", "#ff464d")
    shade(art, oval(450,706,23,10), "#ffefc5", 8, 0, .68)
    paw = polygon(curve((248, 722),(258, 660, 328, 673, 405, 725),
        (488, 781, 435, 852, 363, 836), (293, 822, 237, 772, 248, 722)))
    for hand in (paw, ImageOps.mirror(paw)):
        shade(art, hand, "#105e4d", 12, 10, .32)
        paint(art, hand, "#fffffa", "#cff3df")
    art.putalpha(tile)
    return art.resize((1024,1024), Image.Resampling.LANCZOS)


def resize(image, size):
    return image.resize((size, size), Image.Resampling.LANCZOS)


def make_banner(icon, sidebar):
    size = (164, 314) if sidebar else (150, 57)
    canvas = Image.new("RGBA", size, "#f1faf6")
    if sidebar:
        canvas.alpha_composite(resize(icon, 108), (28, 68))
        draw = ImageDraw.Draw(canvas)
        font = ImageFont.truetype("msyhbd.ttc", 25)
        draw.text((82, 200), "松伴", fill="#07564b", font=font, anchor="mm")
        font = ImageFont.truetype("segoeuib.ttf", 15)
        draw.text((82, 229), "SongBan", fill="#18856f", font=font, anchor="mm")
    else:
        canvas.alpha_composite(resize(icon, 44), (5, 6))
        font = ImageFont.truetype("segoeuib.ttf", 19)
        ImageDraw.Draw(canvas).text((98, 27), "SongBan", fill="#07564b", font=font, anchor="mm")
    return canvas.convert("RGB")


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    icon = build_icon()
    icon.save(OUTPUT / "SongBan-1024.png")
    resize(icon, 512).save(OUTPUT / "SongBan-preview.png")
    resize(icon, 128).save(OUTPUT / "icon-preview.png")
    shutil.copyfile(OUTPUT / "icon-preview.png", ROOT.parent / "board" / "icon.png")
    sizes = [(n, n) for n in (16, 24, 32, 48, 64, 128, 256)]
    icon.save(OUTPUT / "icon.ico", sizes=sizes, bitmap_format="bmp")
    for name in ["installerIcon.ico", "uninstallerIcon.ico"]:
        shutil.copyfile(OUTPUT / "icon.ico", OUTPUT / name)
    make_banner(icon, False).save(OUTPUT / "installerHeader.bmp")
    sidebar = make_banner(icon, True)
    sidebar.save(OUTPUT / "installerSidebar-preview.png")
    sidebar.save(OUTPUT / "installerSidebar.bmp")
    sidebar.save(OUTPUT / "uninstallerSidebar.bmp")


if __name__ == "__main__":
    main()

