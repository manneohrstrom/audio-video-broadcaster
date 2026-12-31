"""The finished video's YouTube thumbnail (user, 2026-12-01; docs/youtube.md, "Thumbnail").

A frame the user picks in the editor's Title step, with the song's title on it drawn exactly
as the title card in the title sequence (title_render.py: Outfit Bold, capitals, letters 33 %
apart, in the title's colour, centred) but bigger, over the frame darkened a little so the
title reads. The editor's preview draws the same (VideoWindow.js with title-layout.js, the
same numbers: change them in both places).

The frame is taken from the finished video itself, so it has everything the video has at
that moment: the look, the camera move, a dissolve, the border and logo once they're on.

In the edit: thumbnail = {"at_ns": ns from the start of the song's range (as trim_ns),
"darken": 0..MAX_DARKEN}, or none. Saved on the STUDIO drive next to the video
(<song>-video<N>-thumbnail.jpg) and, with YouTube, set on the uploaded video by hub-upload.
"""
import os
import subprocess

import title_render

WIDTH, HEIGHT = 1280, 720          # YouTube's thumbnail size (16:9)
JPEG_QUALITY = 90                  # about 200-400 KB: well under YouTube Studio's 2 MB
TITLE_SIZE = 2 * title_render.CARD_SIZE   # px in the 1920x1080 picture: the video's card is too small at thumbnail size
MAX_DARKEN = 0.8
DEFAULT_DARKEN = 0.3
NS_PER_SECOND = 1_000_000_000
FRAME_S = 1 / 30


def frame_time_s(thumbnail, trim_ns, video_length_s):
    """Where the picked frame is in the finished video (seconds from its start).

    The video starts at the edit's trim start. Clamped into the video.
    """
    start_ns = trim_ns[0] if trim_ns else 0
    at_s = (int(thumbnail["at_ns"]) - start_ns) / NS_PER_SECOND
    return min(max(0.0, at_s), max(0.0, video_length_s - FRAME_S))


def title_for(title, song_name):
    """The thumbnail's text: the title card's (the title in capitals), else the song's name."""
    return title_render.title_text(title or {}) or (song_name or "").strip().upper()


def extract_frame(video_path, at_s, frame_path):
    """One frame of the finished video as a PNG (1920x1080)."""
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", "%.3f" % at_s, "-i", video_path,
                    "-frames:v", "1", frame_path], check=True, timeout=120)
    if not os.path.exists(frame_path):
        raise RuntimeError("no frame at %.2f s" % at_s)


def compose(frame_path, text, colour, darken, fonts_dir, out_path):
    """The thumbnail: the frame, darkened by `darken`, with the title card on top, as a 1280x720 JPEG."""
    from PIL import Image                           # python3-pil on the hub, as title_render
    picture = Image.open(frame_path).convert("RGB")
    if picture.size != (title_render.WIDTH, title_render.HEIGHT):
        picture = picture.resize((title_render.WIDTH, title_render.HEIGHT), Image.LANCZOS)
    darken = min(MAX_DARKEN, max(0.0, float(darken)))
    if darken:
        picture = Image.blend(picture, Image.new("RGB", picture.size, (0, 0, 0)), darken)
    picture = picture.convert("RGBA")
    card = title_render.card_image(title_render.Letters(fonts_dir), text, colour or title_render.CREAM,
                                   largest=TITLE_SIZE)
    if card:
        image, x, y = card
        picture.alpha_composite(image, (int(x), int(y)))
    picture.convert("RGB").resize((WIDTH, HEIGHT), Image.LANCZOS).save(out_path, "JPEG", quality=JPEG_QUALITY,
                                                                       optimize=True)


def make(video_path, edit, song_name, video_length_s, fonts_dir, out_path):
    """The edit's thumbnail for its finished video, written to out_path.

    Returns out_path, or None when the edit has no thumbnail.
    """
    thumbnail = edit.get("thumbnail")
    if not thumbnail:
        return None
    frame_path = out_path + ".frame.png"
    try:
        extract_frame(video_path, frame_time_s(thumbnail, edit.get("trim_ns"), video_length_s), frame_path)
        title = edit.get("title") or {}
        compose(frame_path, title_for(title, song_name), title.get("colour"),
                thumbnail.get("darken", DEFAULT_DARKEN), fonts_dir, out_path)
    finally:
        if os.path.exists(frame_path):
            os.remove(frame_path)
    return out_path
