"""Instagram Reel of the daily picks (user 2026-11-18: feed carousels reach almost no one at our size; Reels reach
non-followers). The carousel slides (cover list, each pick card, the parlay card, the season card) become one 9:16 MP4
slideshow: each 4:5 card centred on the brand background (cards.story_frame), a short crossfade between them.

Music: royalty-free tracks only (licensed for social video; never commercial songs: Instagram mutes or blocks them
on business accounts and it is infringement). Tracks live in the private Storage bucket `content` under `music/`
(local runs: data/music/); one per day, rotating by date. No tracks -> a silent audio track (valid for Instagram).

ffmpeg: the system binary (preinstalled on GitHub's ubuntu-latest), else the imageio-ffmpeg wheel if installed.
Any failure -> the caller posts the carousel instead.
"""
from __future__ import annotations

import datetime as dt
import shutil
import subprocess
import tempfile
from pathlib import Path

FPS = 30
COVER_SEC, SLIDE_SEC, LAST_SEC, FADE = 3.0, 2.6, 3.0, 0.35
MUSIC_PREFIX = "music"
MUSIC_EXT = (".mp3", ".m4a", ".aac", ".wav")
LOCAL_MUSIC = Path(__file__).resolve().parents[2] / "data" / "music"


def ffmpeg_bin() -> str | None:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:                            # noqa: BLE001 - not installed
        return None


def durations(n: int) -> list[float]:
    """Seconds each frame is on screen (the cover and the last card a little longer)."""
    if n <= 0:
        return []
    if n == 1:
        return [COVER_SEC]
    return [COVER_SEC] + [SLIDE_SEC] * (n - 2) + [LAST_SEC]


def total_sec(n: int) -> float:
    return round(sum(durations(n)) - FADE * max(n - 1, 0), 3)


def filter_graph(n: int, music: bool) -> str:
    """Scale every frame, crossfade them in order, and trim + fade the audio to the video's length."""
    d, total = durations(n), total_sec(n)
    parts = [f"[{i}:v]scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2,"
             f"setsar=1,fps={FPS},format=yuv420p,settb=AVTB[f{i}]" for i in range(n)]
    last, t = "f0", 0.0
    for i in range(1, n):
        t += d[i - 1] - FADE
        out = f"x{i}"
        parts.append(f"[{last}][f{i}]xfade=transition=fade:duration={FADE}:offset={t:.3f}[{out}]")
        last = out
    parts.append(f"[{last}]null[v]")
    fade_out = max(total - 1.5, 0)
    a = f"[{n}:a]atrim=0:{total},asetpts=PTS-STARTPTS"
    a += f",afade=t=in:d=0.4,afade=t=out:st={fade_out:.3f}:d=1.5,volume=0.85[a]" if music else "[a]"
    parts.append(a)
    return ";".join(parts)


def ffmpeg_cmd(exe: str, frames: list[Path], out_mp4: Path, music: Path | None) -> list[str]:
    cmd = [exe, "-y", "-loglevel", "error"]
    for f, sec in zip(frames, durations(len(frames))):
        cmd += ["-loop", "1", "-t", f"{sec}", "-i", str(f)]
    if music:
        cmd += ["-stream_loop", "-1", "-i", str(music)]
    else:
        cmd += ["-f", "lavfi", "-t", f"{total_sec(len(frames))}", "-i", "anullsrc=r=44100:cl=stereo"]
    cmd += ["-filter_complex", filter_graph(len(frames), music is not None), "-map", "[v]", "-map", "[a]",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-r", str(FPS),
            "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-movflags", "+faststart",
            "-t", f"{total_sec(len(frames))}", str(out_mp4)]
    return cmd


def track_for(day: dt.date, names: list[str]) -> str | None:
    """Today's track: rotate through the library by date (same day = same track on a rebuild)."""
    names = sorted(n for n in names if n.lower().endswith(MUSIC_EXT))
    return names[day.toordinal() % len(names)] if names else None


def fetch_track(day: dt.date, store: str, tmp: Path) -> Path | None:
    """Download today's track (Storage `content/music/`, or data/music/ locally); None = silent."""
    try:
        if store == "supabase":
            from .. import db
            name = track_for(day, db.storage_list("content", MUSIC_PREFIX))
            data = db.storage_get("content", f"{MUSIC_PREFIX}/{name}") if name else None
            if not data:
                return None
            p = tmp / f"track{Path(name).suffix}"
            p.write_bytes(data)
            return p
        names = [p.name for p in LOCAL_MUSIC.glob("*")] if LOCAL_MUSIC.exists() else []
        name = track_for(day, names)
        return LOCAL_MUSIC / name if name else None
    except Exception as e:                       # noqa: BLE001 - music never blocks the post
        print(f"reel music skipped: {e}")
        return None


def make_reel(frames: list[Path], out_mp4: Path, day: dt.date, store: str) -> Path:
    """9:16 frames (PNG) -> MP4. Raises on any failure (the caller falls back to the carousel)."""
    exe = ffmpeg_bin()
    if not exe:
        raise RuntimeError("ffmpeg not found")
    if not frames:
        raise ValueError("no frames")
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        music = fetch_track(day, store, Path(tmp))
        try:
            subprocess.run(ffmpeg_cmd(exe, frames, out_mp4, music), check=True, capture_output=True, timeout=300)
        except subprocess.CalledProcessError as e:
            if music is None:
                raise RuntimeError(f"ffmpeg: {e.stderr.decode(errors='replace')[-400:]}") from e
            print(f"reel with music failed, retrying silent: {e.stderr.decode(errors='replace')[-200:]}")
            subprocess.run(ffmpeg_cmd(exe, frames, out_mp4, None), check=True, capture_output=True, timeout=300)
    if not out_mp4.exists() or out_mp4.stat().st_size < 10_000:
        raise RuntimeError("reel render produced no video")
    return out_mp4
