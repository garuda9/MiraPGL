"""Assemble high-detail 1080p Anime Film MP4 from generated artwork + MiraPGL SIM_FRAMEs + neural voices.

Features:
- Maps all 36 live MiraPGL SIM_FRAMEs across 6 high-detail widescreen anime illustrations
- Smooth 1920x1080 Ken Burns zoom/pan camera motion per scene
- Clean cinema subtitle bar with soft dark backdrop + scene pill
- Warm ambient synth music pad + subtle rain bed (storm scenes) ducked beneath narration
- Reuses all 36 existing Microsoft Neural voice clips (`scene_01.mp3`..`scene_36.mp3`)
"""
import json
import math
import os
import random
import shutil
import struct
import subprocess
import sys
import wave
from pathlib import Path

MYRAPGL_ROOT = Path(__file__).resolve().parent.parent
MYRAPGL_SCRIPT = MYRAPGL_ROOT / "examples" / "ai_village_anime.mj"
ART_DIR = MYRAPGL_ROOT / "examples" / "anime_art"
AUDIO_DIR = MYRAPGL_ROOT / "examples" / "_village_mp4_build" / "audio"
WORK_DIR = MYRAPGL_ROOT / "examples" / "_village_hd_build"
OUT_MP4 = MYRAPGL_ROOT / "examples" / "ai_village_anime_hd.mp4"

WIDTH, HEIGHT = 1920, 1080
FPS = 24

ACT_IMAGES = {
    1: ART_DIR / "01_launch.png",
    2: ART_DIR / "02_math_sprint.png",
    3: ART_DIR / "03_storm_crisis.png",
    4: ART_DIR / "04_assembly_line.png",
    5: ART_DIR / "05_audit_night.png",
    6: ART_DIR / "06_closing_braid.png",
}


def scene_to_act(step):
    if step <= 5:
        return 1
    if step <= 11:
        return 2
    if step <= 19:
        return 3
    if step <= 26:
        return 4
    if step <= 33:
        return 5
    return 6


def find_ffmpeg():
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    local = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages"
    if local.exists():
        for p in local.rglob("ffmpeg.exe"):
            return str(p)
    raise RuntimeError("ffmpeg.exe not found")


def find_ffprobe(ffmpeg_exe):
    p = Path(ffmpeg_exe).with_name("ffprobe.exe")
    if p.exists():
        return str(p)
    return shutil.which("ffprobe") or "ffprobe"


def probe_duration(ffprobe, path):
    proc = subprocess.run(
        [ffprobe, "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        capture_output=True, text=True, check=True,
    )
    return float(proc.stdout.strip())


def get_myrapgl_frames():
    proc = subprocess.run(
        [sys.executable, str(MYRAPGL_ROOT / "myrapgl.py"), "sandbox", str(MYRAPGL_SCRIPT), "--steps", "10000"],
        capture_output=True, text=True, check=True,
    )
    return [json.loads(line[10:]) for line in proc.stdout.splitlines() if line.startswith("SIM_FRAME ")]


def synth_ambient_bed(wav_path, total_sec, storm_ranges):
    """Create a gentle, warm anime-style synth pad + soft rain bed in storm scenes."""
    sr = 22050
    n_samples = int(total_sec * sr)
    # Warm major 9th / ambient chord progression cycling every 16 seconds
    chords = [
        (220.00, 261.63, 329.63, 392.00),  # Am7
        (174.61, 220.00, 261.63, 329.63),  # Fmaj7
        (196.00, 246.94, 293.66, 392.00),  # G
        (261.63, 329.63, 392.00, 493.88),  # Cmaj7
    ]
    rng = random.Random(42)
    rain_lp = 0.0
    buf = bytearray()
    for i in range(n_samples):
        t = i / sr
        chord = chords[int(t / 14.0) % len(chords)]
        # Gentle slow swell
        swell = 0.65 + 0.35 * math.sin(2.0 * math.pi * (t / 7.0))
        pad = 0.0
        for f in chord:
            pad += math.sin(2.0 * math.pi * f * t) * 0.25
        pad *= swell * 0.085

        # Subtle rain hiss during storm scenes
        in_storm = any(a <= t <= b for a, b in storm_ranges)
        rain = 0.0
        if in_storm:
            white = rng.uniform(-1.0, 1.0)
            rain_lp = rain_lp * 0.90 + white * 0.10
            rain = rain_lp * 0.055

        # Fade in/out edges
        fade = 1.0
        if t < 1.5:
            fade = t / 1.5
        elif t > total_sec - 2.5:
            fade = max(0.0, (total_sec - t) / 2.5)

        val = max(-0.95, min(0.95, (pad + rain) * fade))
        buf.extend(struct.pack("<h", int(val * 32767)))

    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(bytes(buf))


def escape_drawtext(s):
    return s.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'").replace("%", "\\%")


def main():
    ffmpeg = find_ffmpeg()
    ffprobe = find_ffprobe(ffmpeg)
    frames = get_myrapgl_frames()
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    seg_dir = WORK_DIR / "segments"
    seg_dir.mkdir(parents=True, exist_ok=True)

    # Check artwork exists (fallback cleanly if user passed custom paths)
    missing = [str(p) for p in ACT_IMAGES.values() if not p.exists()]
    if missing:
        raise FileNotFoundError(f"Missing generated anime art files: {missing}")

    # Pre-probe durations and compute timeline for storm rain bed
    durations = []
    storm_ranges = []
    t_cur = 0.0
    for i, f in enumerate(frames):
        ap = AUDIO_DIR / f"scene_{i+1:02d}.mp3"
        dur = max(2.2, probe_duration(ffprobe, ap) + 0.35)
        durations.append(dur)
        if f["mood"] == "storm":
            storm_ranges.append((t_cur, t_cur + dur))
        t_cur += dur

    total_sec = t_cur
    print(f"[TIMELINE] {len(frames)} scenes, total={total_sec:.2f}s", flush=True)

    # Build individual 1080p Ken Burns video+voice segments
    seg_paths = []
    font_path = r"C\:/Windows/Fonts/segoeuib.ttf"
    for i, (f, dur) in enumerate(zip(frames, durations)):
        act = scene_to_act(f["step"])
        img_path = ACT_IMAGES[act]
        ap = AUDIO_DIR / f"scene_{i+1:02d}.mp3"
        n_frames = max(24, int(round(dur * FPS)))

        # Alternate gentle Ken Burns motion (zoom in / zoom out / slow pan)
        mode = i % 4
        if mode == 0:
            z_expr = f"min(zoom+0.00055,1.16)"
            x_expr = "iw/2-(iw/zoom/2)"
            y_expr = "ih/2-(ih/zoom/2)"
        elif mode == 1:
            z_expr = f"if(eq(on,1),1.15,max(1.0,zoom-0.00055))"
            x_expr = "iw/2-(iw/zoom/2)"
            y_expr = "ih/2-(ih/zoom/2)"
        elif mode == 2:
            z_expr = "1.12"
            x_expr = f"(iw-iw/zoom)*on/{n_frames}"
            y_expr = "ih/2-(ih/zoom/2)"
        else:
            z_expr = "1.12"
            x_expr = f"(iw-iw/zoom)*(1-on/{n_frames})"
            y_expr = "ih/2-(ih/zoom/2)"

        label_txt = escape_drawtext(f["label"])
        counter_txt = f"SCENE {f['step']} / {f['total']}"

        vf = (
            f"scale=2240:1260:force_original_aspect_ratio=increase,crop=2240:1260,"
            f"zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}':d={n_frames}:s={WIDTH}x{HEIGHT}:fps={FPS},"
            f"vignette=PI/6,"
            f"fade=t=in:st=0:d=0.35,fade=t=out:st={max(0.1, dur-0.35):.3f}:d=0.35,"
            f"drawbox=x=0:y={HEIGHT-118}:w={WIDTH}:h=118:color=black@0.62:t=fill,"
            f"drawbox=x=38:y=32:w=180:h=40:color=black@0.58:t=fill,"
            f"drawtext=fontfile='{font_path}':text='{counter_txt}':fontcolor=0xFDE047:fontsize=20:x=56:y=42,"
            f"drawtext=fontfile='{font_path}':text='{label_txt}':fontcolor=white:fontsize=34:x=(w-text_w)/2:y={HEIGHT-80}"
        )

        seg_mp4 = seg_dir / f"seg_{i+1:02d}.mp4"
        subprocess.run([
            ffmpeg, "-y", "-v", "error",
            "-loop", "1", "-i", str(img_path),
            "-i", str(ap),
            "-vf", vf,
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2",
            "-t", f"{dur:.3f}",
            str(seg_mp4),
        ], check=True)
        seg_paths.append(seg_mp4)
        print(f"[SEG] {i+1}/{len(frames)} Act {act} ({dur:.2f}s) -> {seg_mp4.name}", flush=True)

    # Concatenate segments
    concat_txt = WORK_DIR / "concat.txt"
    concat_txt.write_text("\n".join(f"file '{p.as_posix()}'" for p in seg_paths), encoding="utf-8")
    raw_mp4 = WORK_DIR / "raw_concat.mp4"
    subprocess.run([
        ffmpeg, "-y", "-v", "error",
        "-f", "concat", "-safe", "0",
        "-i", str(concat_txt),
        "-c", "copy",
        str(raw_mp4),
    ], check=True)

    # Synthesize warm ambient music + storm rain bed and mix cleanly under voice
    bed_wav = WORK_DIR / "ambient_bed.wav"
    print("[AUDIO] Synthesizing ambient score + storm rain bed...", flush=True)
    synth_ambient_bed(bed_wav, total_sec + 1.0, storm_ranges)

    subprocess.run([
        ffmpeg, "-y", "-v", "error",
        "-i", str(raw_mp4),
        "-i", str(bed_wav),
        "-filter_complex", "[0:a]volume=1.0[v];[1:a]volume=0.85,aformat=channel_layouts=stereo[bg];[v][bg]amix=inputs=2:duration=first:dropout_transition=2[aout]",
        "-map", "0:v", "-map", "[aout]",
        "-c:v", "copy",
        "-c:a", "aac", "-b:a", "160k",
        "-movflags", "+faststart",
        str(OUT_MP4),
    ], check=True)

    size_mb = OUT_MP4.stat().st_size / (1024 * 1024)
    print(f"DONE: {OUT_MP4} ({size_mb:.2f} MB)", flush=True)


if __name__ == "__main__":
    main()
