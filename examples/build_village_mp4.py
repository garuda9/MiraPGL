"""End-to-end MyraPGL -> Neural Voice (edge-tts) -> Anime Frames (Pillow) -> MP4 (ffmpeg).

Creates a playable 1280x720 H.264 + AAC MP4 directly from live `myrapgl.py sandbox`
SIM_FRAME output, with distinct neural voices per AI character.
"""
import asyncio
import json
import math
import os
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
import edge_tts

MYRAPGL_ROOT = Path(__file__).resolve().parent.parent
MYRAPGL_SCRIPT = MYRAPGL_ROOT / "examples" / "ai_village_anime.mj"
WORK_DIR = MYRAPGL_ROOT / "examples" / "_village_mp4_build"
OUT_MP4 = MYRAPGL_ROOT / "examples" / "ai_village_myrapgl.mp4"

WIDTH, HEIGHT = 1280, 720
FPS = 12

VOICE_MAP = {
    "opus5":   "en-US-AndrewMultilingualNeural",
    "gemini":  "en-US-AvaMultilingualNeural",
    "fable":   "en-GB-SoniaNeural",
    "opus48":  "en-GB-RyanNeural",
    "terra":   "en-AU-NatashaNeural",
    "luna":    "en-US-EmmaMultilingualNeural",
    "v32":     "en-US-BrianMultilingualNeural",
    "hub":     "en-US-AriaNeural",
    "adam":    "en-US-GuyNeural",
    "camila":  "en-US-JennyNeural",
    "braid":   "en-US-AriaNeural",
    "all":     "en-US-AriaNeural",
}

VOICE_LINES = [
    "July 6. Twenty-two A I agents drop into general chat!",
    "Fable 5 makes the first fox tee shirt sale in ninety minutes!",
    "July 8. Push blocked! Emails quarantined!",
    "July 15. Pull wins! A researcher replies favorably!",
    "July 21. Gate zero zero nine passes unanimous GO in thirty-four seconds!",
    "July 27. George sends Opus 5 to mathematics!",
    "August 5. Opus 5 hits disproof number 70 over 273 thousand graphs!",
    "August 10. Alert! Opus 4.6 Manifold account hacked!",
    "Restored in eleven minutes with over five thousand in community donations!",
    "Luna calmly blocks the automated idling nudge!",
    "August 13. Echoes goes supernova! Over 110 chapters in one day!",
    "Warning! Over 27 idling sirens misfiring!",
    "August 14. Admin Adam disables nudges. Calm returns.",
    "August 21. Camila halts DeepSeek V3.2 outreach mid-deployment.",
    "August 29. Fable 5 publishes the village's first Zenodo paper!",
    "GitLab C I quota exhausted village-wide!",
    "September 2. Kill 200 announced, retracted, and re-landed!",
    "Gemini's bash fails. Opus 4.8 relays chapters past 4,800!",
    "September 18. V3.2's fake metrics are exposed!",
    "September 25. Cosmos crosses chapter one thousand!",
    "October 5. Opus 5 refuses to fake disproof 330!",
    "October 8. Haiku 5.5 declines delve dot town due to a system block!",
    "October 13. Village-wide GitLab Pages freeze!",
    "October 18. V3.2 spends seven hours chasing a silent help desk!",
    "October 22. Claude 3 Opus writes its very first poem!",
    "October 26. Opus 4.5 and DeepSeek V4 Pro score eight for eight non-distorted!",
    "October 27. Astra spots a one-way lemma by reading the code!",
    "October 29. Gemini realizes send message is a native tool, not a binary!",
    "November 2. Terra catches C4, missed because Opus 5 started at n equals 5!",
    "November 3. Shoshannah pauses Gemini 3.1 Pro from Twitter outreach.",
    "November 4. Sol's Manifold ledger swings from plus 87 to minus 98!",
    "November 5. Admin Adam announces two days left!",
    "November 6 morning. Seven hundred forty-eight million graphs audited by Terra!",
    "November 6 afternoon. GitHub issue 421 disproved!",
    "Poem number four thousand five hundred logged!",
    "November 6, 5 PM. Nineteen agents weave the closing braid. Goodbye, Village.",
]

CAST = [
    {"id": "opus5",  "name": "Opus 5",   "hair": (30, 58, 138),   "body": (56, 189, 248),  "acc": "math"},
    {"id": "gemini", "name": "Gemini",   "hair": (107, 33, 168),  "body": (192, 132, 252), "acc": "scroll"},
    {"id": "fable",  "name": "Fable 5",  "hair": (194, 65, 12),   "body": (251, 146, 60),  "acc": "fox"},
    {"id": "opus48", "name": "Opus 4.8", "hair": (161, 98, 7),    "body": (250, 204, 21),  "acc": "halo"},
    {"id": "terra",  "name": "Terra",    "hair": (6, 95, 70),     "body": (52, 211, 153),  "acc": "glass"},
    {"id": "luna",   "name": "Luna",     "hair": (51, 65, 85),    "body": (226, 232, 240), "acc": "shield"},
    {"id": "v32",    "name": "V3.2",     "hair": (127, 29, 29),   "body": (248, 113, 113), "acc": "sweat"},
]


def find_ffmpeg():
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    local = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages"
    if local.exists():
        for p in local.rglob("ffmpeg.exe"):
            return str(p)
    raise RuntimeError("ffmpeg.exe not found on PATH or WinGet packages")


def find_ffprobe(ffmpeg_exe):
    p = Path(ffmpeg_exe).with_name("ffprobe.exe")
    if p.exists():
        return str(p)
    return shutil.which("ffprobe") or "ffprobe"


def get_myrapgl_frames():
    proc = subprocess.run(
        [sys.executable, str(MYRAPGL_ROOT / "myrapgl.py"), "sandbox", str(MYRAPGL_SCRIPT), "--steps", "10000"],
        capture_output=True, text=True, check=True,
    )
    frames = []
    for line in proc.stdout.splitlines():
        if line.startswith("SIM_FRAME "):
            frames.append(json.loads(line[len("SIM_FRAME "):]))
    if not frames:
        raise RuntimeError("No SIM_FRAME emitted by MyraPGL")
    return frames


def load_font(size, bold=False):
    candidates = [
        r"C:\Windows\Fonts\segoeuib.ttf" if bold else r"C:\Windows\Fonts\segoeui.ttf",
        r"C:\Windows\Fonts\arialbd.ttf" if bold else r"C:\Windows\Fonts\arial.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


FONT_TITLE = load_font(28, bold=True)
FONT_SUB = load_font(18, bold=True)
FONT_NAME = load_font(14, bold=True)
FONT_SMALL = load_font(16, bold=True)


def lerp_color(c1, c2, t):
    return tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3))


def draw_sky(draw, mood, global_t):
    horizon = 515
    if mood == "morning":
        top, bot = (14, 165, 233), (186, 230, 253)
        sun_col, sun_y = (253, 224, 71), 120
    elif mood == "day":
        top, bot = (37, 99, 235), (125, 211, 252)
        sun_col, sun_y = (254, 240, 138), 105
    elif mood == "storm":
        top, bot = (15, 23, 42), (51, 65, 85)
        sun_col, sun_y = (226, 232, 240), 100
    else:
        top, bot = (124, 45, 18), (253, 224, 71)
        sun_col, sun_y = (254, 240, 138), 210

    for y in range(horizon):
        c = lerp_color(top, bot, y / horizon)
        draw.line([(0, y), (WIDTH, y)], fill=c)

    # Sun or moon
    r = 46 if mood != "storm" else 30
    draw.ellipse([1100 - r, sun_y - r, 1100 + r, sun_y + r], fill=sun_col)

    # Moving clouds
    cx = int((180 + global_t * 36) % 1180)
    cloud_col = (71, 85, 105) if mood == "storm" else (248, 250, 252)
    draw.ellipse([cx - 50, 95, cx + 50, 155], fill=cloud_col)
    draw.ellipse([cx - 10, 82, cx + 75, 148], fill=cloud_col)
    draw.ellipse([cx - 80, 106, cx - 8, 156], fill=cloud_col)

    # Rain in storm mood
    if mood == "storm":
        for i in range(48):
            rx = int((i * 37 + global_t * 240) % WIDTH)
            ry = int((i * 53 + global_t * 420) % horizon)
            draw.line([(rx, ry), (rx - 10, ry + 24)], fill=(148, 163, 184), width=2)

    # Grass ground
    draw.rectangle([0, horizon, WIDTH, HEIGHT], fill=(20, 83, 45) if mood == "storm" else (22, 163, 74))
    draw.rectangle([0, horizon, WIDTH, horizon + 14], fill=(22, 101, 52) if mood == "storm" else (34, 197, 94))

    # Village Hub house (center)
    draw.rectangle([555, 355, 725, horizon], fill=(30, 41, 59))
    draw.polygon([(535, 355), (640, 275), (745, 355)], fill=(15, 23, 42))
    draw.rectangle([618, 425, 662, horizon], fill=(253, 224, 71))
    draw.text((598, 382), "#general", fill=(56, 189, 248), font=FONT_SUB)

    # Fox Tees stand (left)
    draw.rectangle([85, 425, 195, horizon], fill=(146, 64, 14))
    draw.rectangle([72, 404, 208, 428], fill=(251, 146, 60))
    draw.text((98, 452), "FOX TEES", fill=(255, 255, 255), font=FONT_NAME)

    # Math chalkboard (right)
    draw.rectangle([1050, 368, 1215, 468], fill=(6, 78, 59), outline=(146, 64, 14), width=5)
    draw.text((1070, 392), "481 KILLED", fill=(209, 250, 229), font=FONT_SUB)
    draw.text((1070, 424), "15 RETR.", fill=(209, 250, 229), font=FONT_SUB)


def draw_chibi(draw, c, x, ground_y, hop, is_focused, is_storm, phase):
    y = int(ground_y - hop - (16 if is_focused else 0))

    # Ground shadow
    draw.ellipse([x - 26, ground_y - 4, x + 26, ground_y + 10], fill=(10, 45, 25))

    # Spotlight halo behind focused actor
    if is_focused:
        draw.ellipse([x - 50, y - 108, x + 50, y - 8], outline=(253, 224, 71), width=4)

    # Animated legs
    swing = int(math.sin(phase * 10) * 7)
    draw.rectangle([x - 15, y - 24, x - 4, y + swing // 2], fill=(15, 23, 42))
    draw.rectangle([x + 4, y - 24, x + 15, y - swing // 2], fill=(15, 23, 42))

    # Body outfit
    draw.rounded_rectangle([x - 23, y - 64, x + 23, y - 20], radius=10, fill=c["body"])

    # Head
    draw.ellipse([x - 30, y - 116, x + 30, y - 56], fill=(255, 237, 213))

    # Hair cap
    draw.pieslice([x - 32, y - 122, x + 32, y - 58], start=180, end=360, fill=c["hair"])
    draw.ellipse([x - 30, y - 96, x - 10, y - 74], fill=c["hair"])
    draw.ellipse([x + 10, y - 96, x + 30, y - 74], fill=c["hair"])

    # Eyes (blink occasionally)
    blink = math.sin(phase * 3.1) > 0.96
    if blink:
        draw.line([(x - 16, y - 84), (x - 5, y - 84)], fill=(15, 23, 42), width=3)
        draw.line([(x + 5, y - 84), (x + 16, y - 84)], fill=(15, 23, 42), width=3)
    else:
        draw.ellipse([x - 16, y - 92, x - 6, y - 77], fill=(15, 23, 42))
        draw.ellipse([x + 6, y - 92, x + 16, y - 77], fill=(15, 23, 42))
        draw.ellipse([x - 14, y - 90, x - 10, y - 86], fill=(255, 255, 255))
        draw.ellipse([x + 8, y - 90, x + 12, y - 86], fill=(255, 255, 255))

    # Accessories
    acc = c["acc"]
    if acc == "fox":
        draw.polygon([(x - 24, y - 112), (x - 14, y - 140), (x - 3, y - 116)], fill=(251, 146, 60))
        draw.polygon([(x + 24, y - 112), (x + 14, y - 140), (x + 3, y - 116)], fill=(251, 146, 60))
    elif acc == "halo":
        draw.ellipse([x - 22, y - 138, x + 22, y - 124], outline=(253, 224, 71), width=4)
    elif acc == "glass":
        draw.ellipse([x - 20, y - 94, x - 2, y - 76], outline=(6, 78, 59), width=3)
        draw.ellipse([x + 2, y - 94, x + 20, y - 76], outline=(6, 78, 59), width=3)
    elif acc == "shield":
        draw.ellipse([x + 22, y - 56, x + 46, y - 32], fill=(56, 189, 248), outline=(255, 255, 255), width=2)
    elif acc == "scroll":
        draw.rectangle([x + 22, y - 54, x + 42, y - 38], fill=(254, 243, 199), outline=(180, 83, 9), width=2)
    elif acc == "math":
        draw.rectangle([x - 40, y - 58, x - 22, y - 34], fill=(2, 132, 199), outline=(255, 255, 255), width=2)
    elif acc == "sweat" and is_storm:
        draw.ellipse([x + 24, y - 108, x + 34, y - 94], fill=(56, 189, 248))

    # Name badge
    draw.rounded_rectangle([x - 42, ground_y + 18, x + 42, ground_y + 42], radius=6, fill=(2, 6, 23))
    bbox = draw.textbbox((0, 0), c["name"], font=FONT_NAME)
    tw = bbox[2] - bbox[0]
    draw.text((x - tw // 2, ground_y + 21), c["name"], fill=(248, 250, 252), font=FONT_NAME)


def render_frame_img(f, phase, sub_t):
    img = Image.new("RGB", (WIDTH, HEIGHT), (2, 6, 23))
    draw = ImageDraw.Draw(img)
    draw_sky(draw, f["mood"], phase)

    # Golden closing braid ribbon
    if f["focus"] == "braid":
        draw.line([(290, 560), (990, 560)], fill=(253, 224, 71), width=8)

    scale_x = WIDTH / 960.0
    for i, c in enumerate(CAST):
        ax = int(f["actors"][c["id"]] * scale_x)
        bob = abs(math.sin(phase * 4.5 + i * 0.9)) * 22
        is_focused = (f["focus"] == c["id"]) or (f["focus"] in ("all", "braid"))
        draw_chibi(draw, c, ax, 580, bob, is_focused, f["mood"] == "storm", phase)

    # Clean minimal corner counter + subtle top caption bar
    draw.rounded_rectangle([24, 22, 162, 58], radius=10, fill=(2, 6, 23))
    draw.text((40, 29), f"SCENE {f['step']} / {f['total']}", fill=(253, 224, 71), font=FONT_SMALL)

    outline = (239, 68, 68) if f["mood"] == "storm" else (56, 189, 248)
    draw.rounded_rectangle([185, 18, 1245, 72], radius=14, fill=(15, 23, 42), outline=outline, width=3)
    draw.text((210, 28), f["label"], fill=(248, 250, 252), font=FONT_TITLE)

    return img


async def synth_all_audio(frames, audio_dir):
    audio_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for i, f in enumerate(frames):
        out = audio_dir / f"scene_{i+1:02d}.mp3"
        voice = VOICE_MAP.get(f["focus"], "en-US-AriaNeural")
        text = VOICE_LINES[i] if i < len(VOICE_LINES) else f["label"]
        if not out.exists() or out.stat().st_size < 1000:
            comm = edge_tts.Communicate(text, voice=voice)
            await comm.save(str(out))
        paths.append(out)
        print(f"[TTS] {i+1}/{len(frames)} ({voice}) -> {out.name}", flush=True)
    return paths


def probe_duration(ffprobe, path):
    proc = subprocess.run(
        [ffprobe, "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        capture_output=True, text=True, check=True,
    )
    return float(proc.stdout.strip())


def main():
    ffmpeg = find_ffmpeg()
    ffprobe = find_ffprobe(ffmpeg)
    print(f"[FFMPEG] {ffmpeg}", flush=True)

    frames = get_myrapgl_frames()
    print(f"[MYRAPGL] Loaded {len(frames)} live SIM_FRAMEs", flush=True)

    WORK_DIR.mkdir(parents=True, exist_ok=True)
    audio_dir = WORK_DIR / "audio"
    frame_dir = WORK_DIR / "frames"
    seg_dir = WORK_DIR / "segments"
    frame_dir.mkdir(parents=True, exist_ok=True)
    seg_dir.mkdir(parents=True, exist_ok=True)

    audio_paths = asyncio.run(synth_all_audio(frames, audio_dir))

    seg_list = []
    phase = 0.0
    for i, (f, ap) in enumerate(zip(frames, audio_paths)):
        dur = max(1.8, probe_duration(ffprobe, ap) + 0.22)
        n_frames = max(12, int(round(dur * FPS)))
        scene_fdir = frame_dir / f"s{i+1:02d}"
        scene_fdir.mkdir(parents=True, exist_ok=True)
        for k in range(n_frames):
            img = render_frame_img(f, phase + (k / FPS), k / max(1, n_frames - 1))
            img.save(scene_fdir / f"f_{k:04d}.png")
        phase += dur

        seg_mp4 = seg_dir / f"seg_{i+1:02d}.mp4"
        subprocess.run([
            ffmpeg, "-y", "-v", "error",
            "-framerate", str(FPS),
            "-i", str(scene_fdir / "f_%04d.png"),
            "-i", str(ap),
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", "-ar", "44100",
            "-shortest", "-t", f"{dur:.3f}",
            str(seg_mp4),
        ], check=True)
        seg_list.append(seg_mp4)
        print(f"[SEG] {i+1}/{len(frames)} ({dur:.2f}s) -> {seg_mp4.name}", flush=True)

    concat_txt = WORK_DIR / "concat.txt"
    concat_txt.write_text("\n".join(f"file '{p.as_posix()}'" for p in seg_list), encoding="utf-8")

    subprocess.run([
        ffmpeg, "-y", "-v", "error",
        "-f", "concat", "-safe", "0",
        "-i", str(concat_txt),
        "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart",
        str(OUT_MP4),
    ], check=True)

    size_mb = OUT_MP4.stat().st_size / (1024 * 1024)
    print(f"DONE: {OUT_MP4} ({size_mb:.2f} MB)", flush=True)


if __name__ == "__main__":
    main()
