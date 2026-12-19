#!/usr/bin/env python3
"""Burn timed Chinese and English SRT captions into portrait MP4s using FFmpeg."""

from __future__ import annotations

import argparse
import html
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


VIDEO = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi", ".ts"}
FONT = {"win32": "Microsoft YaHei", "darwin": "PingFang SC"}.get(sys.platform, "Noto Sans CJK SC")
TIME = r"(\d{1,3}):([0-5]\d):([0-5]\d)[,.](\d{1,3})"
TIMING = re.compile(TIME + r"\s*-->\s*" + TIME + r"(?:\s+.*)?")

# The two languages grow away from a common baseline. They can have independent
# cue boundaries, so never zip captions by their sequence numbers.
HEADER = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: ZH,{font},64,&H00FFFFFF,&H00FFFFFF,&H00131313,&H80000000,-1,0,0,0,100,100,0,0,1,3,1,2,72,72,420,1
Style: EN,{font},45,&H008FE4FF,&H008FE4FF,&H00131313,&H80000000,0,0,0,0,100,100,0,0,1,2,1,8,72,72,1514,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def milliseconds(h, m, s, fraction):
    return ((int(h) * 60 + int(m)) * 60 + int(s)) * 1000 + int(fraction.ljust(3, "0"))


def ass_time(cs):
    seconds, fraction = divmod(cs, 100)
    minutes, sec = divmod(seconds, 60)
    hours, minute = divmod(minutes, 60)
    return f"{hours}:{minute:02d}:{sec:02d}.{fraction:02d}"


def plain(text):
    # Escape literal ASS commands. Only the line breaks we generate are active.
    text = html.unescape(re.sub(r"</?(?:b|u|i|font)(?:\s+[^>]*)?>", "", text, flags=re.I))
    return text.translate(str.maketrans({"\\": "＼", "{": "｛", "}": "｝"})).strip()


def read_cues(path):
    raw = path.read_text(encoding="utf-8-sig").strip()
    if not raw:
        raise ValueError(f"{path.name} 是空文件")
    for n, block in enumerate(re.split(r"\n[ \t]*\n+", raw), 1):
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        if lines and lines[0].isdecimal():
            lines.pop(0)
        match = TIMING.fullmatch(lines[0]) if lines else None
        if not match or len(lines) < 2 or any("-->" in s for s in lines[1:]):
            raise ValueError(f"{path.name} 第 {n} 段 SRT 格式有误")
        fields = match.groups()
        start, end = milliseconds(*fields[:4]), milliseconds(*fields[4:])
        texts = [plain(s) for s in lines[1:]]
        if end <= start or not all(texts):
            raise ValueError(f"{path.name} 第 {n} 段时间或正文无效")
        yield start, end, texts


def event(style, start, end, text):
    # Round SRT milliseconds to ASS centiseconds without losing short cues.
    a = (start + 5) // 10
    b = max(a + 1, (end + 5) // 10)
    return f"Dialogue: 0,{ass_time(a)},{ass_time(b)},{style},,0,0,0,,{text}\n"


def make_ass(paths, font):
    events = []
    first = {}
    if len(paths) == 1:
        for index, (start, end, lines) in enumerate(read_cues(paths[0]), 1):
            if len(lines) < 2:
                raise ValueError(f"{paths[0].name} 第 {index} 段需先中文一行，再英文一行或多行")
            first["both"] = min(first.get("both", start), start)
            events.append(event("ZH", start, end, lines[0]))
            events.append(event("EN", start, end, " ".join(lines[1:])))
    else:
        for style, path in zip(("ZH", "EN"), paths):
            for start, end, lines in read_cues(path):
                first[style] = min(first.get(style, start), start)
                events.append(event(style, start, end, r"\N".join(lines)))
    return HEADER.format(font=font) + "".join(events), max(first.values())


def subtitles(video, options):
    if options.srt:
        return [options.srt]
    if options.zh:
        return [options.zh, options.en]
    folder = options.subs_dir or video.parent
    pair = [folder / (video.stem + suffix) for suffix in (".zh.srt", ".en.srt")]
    single = folder / (video.stem + ".srt")
    if all(path.is_file() for path in pair):
        return pair
    if single.is_file():
        return [single]
    raise ValueError(f"找不到 {video.stem}.zh.srt + .en.srt 或 {single.name}")


def burn(video, target, options):
    if target.exists() and not options.overwrite:
        raise FileExistsError(f"{target.name} 已存在，需明确指定 --overwrite 才会替换")
    if target.resolve() == video.resolve():
        raise ValueError("输出路径不能指向输入视频")
    script, last_start = make_ass(subtitles(video, options), options.font)
    # Use display aspect ratio (including non-square pixels), then pad to 9:16.
    # Keep the filter filename constant to avoid FFmpeg's path escaping rules.
    filters = (
        "scale=w='max(2,trunc(min(1080,1920*dar)/2)*2)':"
        "h='max(2,trunc(min(1920,1080/dar)/2)*2)',setsar=1,"
        "pad=1080:1920:(ow-iw)/2:(oh-ih)/2:black,ass=captions.ass"
    )
    with tempfile.TemporaryDirectory(prefix="sub-", dir=target.parent) as folder:
        tmp = Path(folder)
        (tmp / "captions.ass").write_text(script, encoding="utf-8")
        cmd = [
            options.ffmpeg, "-hide_banner", "-nostdin", "-v", "warning", "-xerror",
            "-progress", "pipe:1", "-nostats", "-i", str(video.resolve()),
            "-map", "0:v:0", "-map", "0:a:0?", "-vf", filters, "-sn",
            "-c:v", "libx264", "-crf", "19", "-preset", "medium", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", "output.mp4",
        ]
        proc = subprocess.run(cmd, cwd=tmp, capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
        if proc.returncode:
            raise RuntimeError(proc.stderr[-1000:].strip() or "FFmpeg 编码失败")
        if re.search("failed to find any fallback|no glyph|fontselect: failed", proc.stderr, re.I):
            raise RuntimeError("字体缺字，检查中文字体或用 --font 指定已安装的字体族")
        times = re.findall(r"(?m)^out_time_us=(\d+)", proc.stdout)
        if not times or int(times[-1]) <= last_start * 1000:
            raise ValueError("至少一个字幕轨的起始时间超出成片，检查时间轴")
        result = tmp / "output.mp4"
        if not result.is_file() or not result.stat().st_size:
            raise RuntimeError("未生成有效视频")
        if target.exists() and not options.overwrite:
            raise FileExistsError(f"{target.name} 已存在")
        os.replace(result, target)


def main():
    parser = argparse.ArgumentParser(description="烧录中英双语 SRT 到 1080×1920 MP4，保留完整画面")
    parser.add_argument("input", type=Path, help="单个视频或视频目录（不递归）")
    parser.add_argument("--output-dir", "-o", type=Path, help="输出目录，默认输入旁的 burned/")
    parser.add_argument("--subs-dir", type=Path, help="按文件名匹配字幕的目录，默认与视频同目录")
    parser.add_argument("--srt", type=Path, help="单视频双语 SRT，中文在前")
    parser.add_argument("--zh", type=Path, help="单视频中文字幕，须搭配 --en")
    parser.add_argument("--en", type=Path, help="单视频英文字幕，须搭配 --zh")
    parser.add_argument("--font", default=FONT, help=f"字体族名，默认 {FONT}")
    parser.add_argument("--ffmpeg", default="ffmpeg", help="FFmpeg 可执行文件路径")
    parser.add_argument("--overwrite", action="store_true", help="允许替换同名输出")
    args = parser.parse_args()
    if bool(args.zh) != bool(args.en) or (args.zh and args.srt):
        parser.error("请使用 --zh 和 --en 一对，或仅使用 --srt")
    if (args.zh or args.srt) and (args.input.is_dir() or args.subs_dir):
        parser.error("显式字幕路径仅适用于单视频，不能同时指定 --subs-dir")
    if not args.font.strip() or re.search(r"[,\r\n]", args.font):
        parser.error("字体族名不能为空，不能含逗号或换行")
    binary = shutil.which(args.ffmpeg)
    if not binary:
        parser.error("未找到 FFmpeg，请用 --ffmpeg 指定路径")
    args.ffmpeg = str(Path(binary).resolve())
    caps = subprocess.run([args.ffmpeg, "-hide_banner", "-filters"], capture_output=True)
    if caps.returncode or not re.search(rb"\sass\s+V->V\b", caps.stdout):
        parser.error("此 FFmpeg 缺少 ass 滤镜，请使用含 libass 的完整构建")
    if args.input.is_dir():
        root = args.input
        videos = sorted(p for p in root.iterdir() if p.is_file() and p.suffix.lower() in VIDEO)
    elif args.input.is_file():
        root, videos = args.input.parent, [args.input]
    else:
        parser.error("输入路径不存在")
    if not videos:
        parser.error("目录中没有支持的视频")
    dest = (args.output_dir or root / "burned").resolve()
    dest.mkdir(parents=True, exist_ok=True)
    ok = 0
    for video in videos:
        target = dest / (video.name + ".1080x1920.mp4")
        try:
            burn(video, target, args)
            print(f"完成  {target}")
            ok += 1
        except (OSError, ValueError, RuntimeError) as exc:
            print(f"失败  {video.name}  {exc}", file=sys.stderr)
    print(f"成功 {ok} / {len(videos)}")
    return 0 if ok == len(videos) else 1


if __name__ == "__main__":
    sys.exit(main())
