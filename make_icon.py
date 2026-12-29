from pathlib import Path
from PIL import Image, ImageDraw

BASE_DIR = Path(__file__).resolve().parent
ASSETS_DIR = BASE_DIR / "assets"
ASSETS_DIR.mkdir(parents=True, exist_ok=True)


def build_icon() -> Path:
    # Draw at 512x512 then downsample cleanly for crisp anti-aliased edges
    size = 512
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Dark rounded background card
    margin = 24
    radius = 112
    draw.rounded_rectangle(
        [margin, margin, size - margin, size - margin],
        radius=radius,
        fill=(22, 24, 35, 255),
        outline=(56, 60, 82, 255),
        width=8,
    )

    # Subtle radial glow behind flame
    glow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow)
    for r, alpha in [(190, 22), (150, 38), (110, 52)]:
        gdraw.ellipse([256 - r, 276 - r, 256 + r, 276 + r], fill=(254, 44, 85, alpha))
    img = Image.alpha_composite(img, glow)
    draw = ImageDraw.Draw(img)

    # Outer flame polygon (Douyin crimson-coral)
    outer_flame = [
        (256, 84),
        (294, 138),
        (332, 184),
        (364, 242),
        (372, 304),
        (356, 358),
        (316, 404),
        (256, 424),
        (196, 404),
        (156, 358),
        (140, 304),
        (150, 246),
        (178, 198),
        (196, 224),
        (206, 178),
        (228, 128),
    ]
    draw.polygon(outer_flame, fill=(254, 44, 85, 255))
    # Smooth outer bottom
    draw.ellipse([146, 224, 366, 422], fill=(254, 44, 85, 255))
    draw.polygon(outer_flame, fill=(254, 44, 85, 255))

    # Mid flame (warm orange)
    mid_flame = [
        (258, 152),
        (294, 206),
        (326, 258),
        (332, 314),
        (310, 368),
        (256, 398),
        (202, 368),
        (180, 314),
        (190, 258),
        (220, 214),
        (232, 232),
    ]
    draw.ellipse([184, 252, 328, 398], fill=(255, 118, 52, 255))
    draw.polygon(mid_flame, fill=(255, 118, 52, 255))

    # Inner core (bright golden yellow)
    inner_flame = [
        (256, 236),
        (286, 286),
        (294, 336),
        (276, 374),
        (256, 386),
        (236, 374),
        (218, 336),
        (226, 286),
    ]
    draw.ellipse([218, 294, 294, 384], fill=(255, 214, 72, 255))
    draw.polygon(inner_flame, fill=(255, 214, 72, 255))

    # Small cyan Douyin-accent spark dot top-right
    draw.ellipse([348, 108, 384, 144], fill=(37, 244, 238, 255))
    draw.ellipse([132, 148, 156, 172], fill=(255, 214, 72, 230))

    ico_path = ASSETS_DIR / "app.ico"
    png_path = ASSETS_DIR / "app.png"
    img.save(png_path, format="PNG")
    img.save(
        ico_path,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print(f"Generated icon: {ico_path}")
    return ico_path


if __name__ == "__main__":
    build_icon()
