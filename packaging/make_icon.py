"""Generate packaging/ModeSwitch.ico (a coloured circle with an M)."""
import os

from PIL import Image, ImageDraw, ImageFont

out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ModeSwitch.ico")
img = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.ellipse((8, 8, 248, 248), fill="#4f8cff")
try:
    font = ImageFont.truetype("segoeuib.ttf", 150)
except OSError:
    font = ImageFont.load_default()
d.text((128, 134), "M", fill="white", font=font, anchor="mm")
img.save(out, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print("wrote", out)
