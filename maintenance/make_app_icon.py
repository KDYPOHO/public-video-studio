"""Draw the project's original navy/white video mark; no external images or fonts."""

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]


def create_icon(target=None):
    target = Path(target) if target else ROOT / "assets/app.ico"
    target.parent.mkdir(parents=True, exist_ok=True)
    canvas = Image.new("RGBA", (1024, 1024), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle((32, 32, 992, 992), radius=220, fill="#162b42")
    draw.rounded_rectangle((170, 260, 800, 755), radius=80, outline="#ffffff", width=58)
    draw.polygon([(795, 400), (900, 333), (900, 680), (795, 613)], fill="#ffffff")
    draw.polygon([(425, 385), (425, 635), (635, 510)], fill="#ffffff")
    draw.ellipse((728, 166, 864, 302), fill="#df4555")
    canvas = canvas.resize((256, 256), Image.Resampling.LANCZOS)
    canvas.save(target, format="ICO", sizes=[(size, size) for size in (16, 24, 32, 48, 64, 128, 256)])
    return target


if __name__ == "__main__":
    print(create_icon())
