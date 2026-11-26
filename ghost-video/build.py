#!/usr/bin/env python3
"""Build the Ghost Core explainer video from script.json.

Images and voiceover come from the Venice API (key injected by the session
proxy, so the Authorization header below is a placeholder). Assets are cached
in assets/, so re-running only regenerates what's missing.
"""
import base64
import json
import os
import subprocess
import textwrap
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).parent
ASSETS = ROOT / "assets"
OUT = ROOT / "out"
W, H = 1080, 1920
FPS = 30
API = "https://api.venice.ai/api/v1"
KEY = os.environ.get("VENICE_API_KEY", "proxy-injected")

FONT_BOLD = "/usr/share/fonts/opentype/inter/Inter-Black.otf"
FONT_SEMI = "/usr/share/fonts/opentype/inter/Inter-SemiBold.otf"
FONT_MED = "/usr/share/fonts/opentype/inter/Inter-Medium.otf"
ACCENT = (255, 82, 82)
WHITE = (255, 255, 255)
GREY = (205, 205, 210)


def post(path, payload):
    req = urllib.request.Request(
        f"{API}{path}",
        data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {KEY}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=300) as r:
        return r.read()


def gen_image(scene, model, dest):
    if dest.exists():
        return
    data = json.loads(post("/image/generate", {
        "model": model, "prompt": scene["prompt"],
        "width": 1024, "height": 1792, "format": "png",
    }))
    dest.write_bytes(base64.b64decode(data["images"][0]))


def gen_voice(scene, voice, dest):
    if dest.exists():
        return
    dest.write_bytes(post("/audio/speech", {
        "model": voice["model"], "voice": voice["voice"],
        "input": scene["say"], "response_format": "mp3",
    }))


def duration(path):
    out = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "csv=p=0", str(path)])
    return float(out)


def fit_font(draw, text, path, max_w, start, min_size=40):
    size = start
    while size > min_size:
        f = ImageFont.truetype(path, size)
        widest = max(draw.textlength(line, font=f) for line in text.split("\n"))
        if widest <= max_w:
            return f
        size -= 4
    return ImageFont.truetype(path, min_size)


def draw_lines(draw, x, y, text, font, fill, spacing=1.18):
    for line in text.split("\n"):
        draw.text((x, y), line, font=font, fill=fill)
        y += int(font.size * spacing)
    return y


def overlay(scene, dest):
    """Transparent PNG: dark gradient at the bottom, kicker, headline, subline."""
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    grad = Image.new("L", (1, H))
    for yy in range(H):
        t = max(0.0, (yy - H * 0.38) / (H * 0.62))
        grad.putpixel((0, yy), int(235 * min(1.0, t * 1.25)))
    img.paste(Image.new("RGBA", (W, H), (0, 0, 0, 255)), (0, 0), grad.resize((W, H)))

    d = ImageDraw.Draw(img)
    margin = 72
    max_w = W - margin * 2

    sub_font = ImageFont.truetype(FONT_MED, 40)
    sub = "\n".join(
        "\n".join(textwrap.wrap(p, 44)) if len(p) > 44 else p
        for p in scene["sub"].split("\n"))
    head_font = fit_font(d, scene["headline"], FONT_BOLD, max_w, 150)
    kick_font = fit_font(d, scene["kicker"], FONT_SEMI, max_w, 40, 26)

    sub_h = int(sub_font.size * 1.3) * len(sub.split("\n"))
    head_h = int(head_font.size * 1.05) * len(scene["headline"].split("\n"))
    y = H - 230 - sub_h - head_h - 80

    y = draw_lines(d, margin, y, scene["kicker"], kick_font, ACCENT) + 18
    y = draw_lines(d, margin, y, scene["headline"], head_font, WHITE, 1.05) + 26
    draw_lines(d, margin, y, sub, sub_font, GREY, 1.3)

    tag = ImageFont.truetype(FONT_MED, 24)
    d.text((margin, H - 110), "AI illustration · opinion & analysis", font=tag, fill=(150, 150, 155))
    img.save(dest)


def end_card(sources, dest):
    img = Image.new("RGB", (W, H), (12, 12, 14))
    d = ImageDraw.Draw(img)
    m = 72
    d.text((m, 520), "SOURCES", font=ImageFont.truetype(FONT_SEMI, 44), fill=ACCENT)
    f = ImageFont.truetype(FONT_MED, 34)
    y = 610
    for s in sources:
        for line in textwrap.wrap(s, 50):
            d.text((m, y), line, font=f, fill=GREY)
            y += 50
        y += 18
    d.text((m, H - 420), "Do your homework\nbefore you buy.", font=ImageFont.truetype(FONT_BOLD, 88), fill=WHITE, spacing=10)
    img.save(dest)


def render_scene(bg, ov, audio, dest, dur, idx):
    frames = int(dur * FPS)
    # Alternate slow zoom-in / zoom-out for a little motion.
    zoom = "min(1.0+0.0009*on,1.12)" if idx % 2 == 0 else "max(1.12-0.0009*on,1.0)"
    vf = (
        f"[0:v]scale={W*2}:{H*2}:force_original_aspect_ratio=increase,crop={W*2}:{H*2},"
        f"zoompan=z='{zoom}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={W}x{H}:fps={FPS}[bg];"
        f"[bg][1:v]overlay=0:0,fade=t=in:st=0:d=0.25,format=yuv420p[v]"
    )
    subprocess.run([
        "ffmpeg", "-y", "-loglevel", "error",
        "-loop", "1", "-i", str(bg), "-i", str(ov), "-i", str(audio),
        "-filter_complex", vf, "-map", "[v]", "-map", "2:a",
        "-af", "apad", "-t", f"{dur:.3f}",
        "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-r", str(FPS),
        "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2", str(dest),
    ], check=True)


def render_end(card, dest, dur=5.0):
    subprocess.run([
        "ffmpeg", "-y", "-loglevel", "error",
        "-loop", "1", "-i", str(card),
        "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
        "-vf", "fade=t=in:st=0:d=0.3,format=yuv420p", "-t", str(dur),
        "-c:v", "libx264", "-crf", "20", "-r", str(FPS),
        "-c:a", "aac", "-b:a", "160k", "-shortest", str(dest),
    ], check=True)


def main():
    spec = json.loads((ROOT / "script.json").read_text())
    ASSETS.mkdir(exist_ok=True)
    OUT.mkdir(exist_ok=True)
    clips = []
    for i, s in enumerate(spec["scenes"]):
        bg = ASSETS / f"{s['id']}.png"
        vo = ASSETS / f"{s['id']}.mp3"
        ov = ASSETS / f"{s['id']}_overlay.png"
        print("scene", s["id"])
        gen_image(s, spec["image_model"], bg)
        gen_voice(s, spec["voice"], vo)
        overlay(s, ov)
        clip = OUT / f"{s['id']}.mp4"
        render_scene(bg, ov, vo, clip, duration(vo) + 0.45, i)
        clips.append(clip)

    card = ASSETS / "end_card.png"
    end_card(spec["sources"], card)
    end = OUT / "99_end.mp4"
    render_end(card, end)
    clips.append(end)

    listing = OUT / "concat.txt"
    listing.write_text("".join(f"file '{c.name}'\n" for c in clips))
    final = ROOT / "ghost-core-debunk.mp4"
    subprocess.run([
        "ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
        "-i", str(listing), "-c:v", "copy",
        "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-c:a", "aac", "-b:a", "160k",
        "-movflags", "+faststart", str(final),
    ], check=True)
    print("done:", final, f"{duration(final):.1f}s")


if __name__ == "__main__":
    main()
