"""The title sequence at the start of the video (user, 2026-11-21; docs/editor.md, "Title sequence").

With the title on, every video opens the same way, timed from the start of the video:

  1. from black, "Brockley Live" fades in (Elastic, a Barlow Regular, 83 px, cream);
  2. it fades out to black, and after 0.2 s of black the song's title fades in (Outfit Bold,
     83 px, letters 33 % apart, capitals, in the title's colour);
  3. the title fades out, the video fades in from black, and a strip along the bottom
     (black at 50 %) shows, left-aligned, in cream, smaller, no extra letter spacing, as typed:
     the strip's title (one line, Outfit Bold), a little space, then who's playing (Outfit
     Regular, one per line) (user, 2026-11-29); after a while it dissolves out.

The music plays from the start of the video underneath (set the video's start a little
earlier to give the cards room). Without the title nothing of this happens.

The editor's preview draws the same thing (static/editor/js/title/title-layout.js) with the
same font file and these same numbers: change them in both places. The render draws each
card once as a PNG with Pillow (ffmpeg's drawtext can't space letters), places every letter
by its advance measured at 100x the size (as the browser's fractional advances; no kerning
in either), and the encoder's filter graph fades them in and out (edit_render.encoder_command).
"""
import os

WIDTH, HEIGHT = 1920, 1080
FONT = "Outfit-Bold.ttf"          # the title card and the strip's title
PEOPLE_FONT = "Outfit-Regular.ttf"  # the strip's people, lighter (user, 2026-11-29)
BRAND_FONT = "Barlow-Elastic.otf"  # "Brockley Live" (user, 2026-11-21: "Elastic", a Barlow Regular)
CREAM = "#f3ead8"                 # "Brockley Live" and the strip's text (user: a creamy white)
BRAND_TEXT = "Brockley Live"         # in Elastic, not capitals (user, 2026-11-21)

CARD_SIZE = 83                    # px in the 1920x1080 picture (user: about 83 points)
CARD_TRACKING = 0.33              # the title's letter spacing, as a fraction of the size (user: about 33 %)
CARD_MAX_WIDTH = 1632             # a longer title gets a smaller size until it fits (144 px each side)
CAP_HEIGHT = 0.706                # Outfit's capitals, as a fraction of the size (centring)
BRAND_TRACKING = 0.0              # "Brockley Live": no extra letter spacing (user, 2026-11-21)
BRAND_CAP_HEIGHT = 0.700          # Elastic's capitals
# Elastic's look is its contextual alternates (calt: stretched A, E, H, R, a, m ... chosen by
# the letters around them), so "Brockley Live" is shaped (HarfBuzz through Pillow's raqm
# layout), not placed letter by letter: word by word, as the browser's canvas shapes it.

DETAIL_SIZE = 38                  # the strip's text (user: much smaller), left-aligned at DETAIL_LEFT
DETAIL_LINE_SPACING = 54          # baseline to baseline
STRIP_TITLE_GAP = 16              # extra space between the strip's title and the people (user, 2026-11-29: "a little")
STRIP_PADDING = 30                # strip edge to the top of the first capitals, and last baseline to the edge
STRIP_DESCENT = 10                # extra room under the last baseline for descenders
STRIP_ALPHA = 0.5                 # the strip's black (user: 50 %)
DETAIL_LEFT = 144                 # the strip's text starts here (user, 2026-11-21: left-aligned)
DETAIL_MAX_WIDTH = 1632

# The sequence, in seconds from the start of the video: (start, length). Stages one and two
# were cut to 75 % of 4 s and 5 s (user, 2026-11-21), with 0.2 s of black between them.
BRAND_IN = (0.0, 0.75)            # "Brockley Live" fades in from black
BRAND_OUT = (2.25, 0.75)          # and out to black: gone at 3.0 s
TITLE_IN = (3.2, 0.75)            # 0.2 s of black, then the title fades in
TITLE_OUT = (6.2, 0.75)           # and out: gone at 6.95 s
VIDEO_IN = (6.95, 1.5)            # the video fades in from black
DETAILS_IN = 7.95                 # the strip starts dissolving in, 1 s after the video starts to
DETAILS_FADE = 0.7                # its dissolve in, and the one out; it stays duration_s in between

# The border and logo ("Border & logo"): with the title sequence, both fade in 2 s after the
# strip is gone (or after the video is in, with no names) (user, 2026-11-21). Without it the
# border is on from the start and the logo fades in at 5 s (user, 2026-11-18).
BRAND_AFTER_SEQUENCE_S = 2.0
LOGO_WITHOUT_TITLE_S = 5.0
LOGO_FADE_S = 1.0                 # the fade in of the logo, and with the sequence of the border too

MAX_LINES = 8
MEASURE_SCALE = 100               # advances measured at 100x the size (Pillow rounds them to whole px)


def lines_below(title):
    """The non-empty lines under the title, trimmed: the strip's people."""
    return [line.strip() for line in title.get("lines") or [] if line.strip()][:MAX_LINES]


def strip_title(title):
    """The strip's one-line title, trimmed ("" for none)."""
    return (title.get("strip_title") or "").strip()


def strip_rows(title):
    """The strip's rows, top to bottom, as [(text, bold)]: its title (if any), then the people."""
    heading = strip_title(title)
    return ([(heading, True)] if heading else []) + [(line, False) for line in lines_below(title)]


def is_shown(title):
    """Is the title sequence on?"""
    return bool(title) and title.get("on") is True


def title_text(title):
    """The title card's text: the title in capitals."""
    return (title.get("text") or "").strip().upper()


def details_end_s(title):
    """When the strip is gone (seconds from the start of the video)."""
    return DETAILS_IN + DETAILS_FADE + float(title.get("duration_s", 6)) + DETAILS_FADE


def sequence_end_s(title):
    """When the sequence is over: the strip gone, or with no names the video in."""
    return details_end_s(title) if strip_rows(title) else VIDEO_IN[0] + VIDEO_IN[1]


def border_start_s(title):
    """When the border starts fading in, or None: on from the first frame (no sequence)."""
    return sequence_end_s(title) + BRAND_AFTER_SEQUENCE_S if is_shown(title) else None


def logo_start_s(title):
    """When the logo starts fading in (seconds from the start of the video)."""
    return sequence_end_s(title) + BRAND_AFTER_SEQUENCE_S if is_shown(title) else LOGO_WITHOUT_TITLE_S


# -- layout: the same numbers as title-layout.js
def letter_positions(text, size, tracking, advance):
    """[(letter, x from the start of the row)] and the row's width (no spacing after the last letter).

    advance(letter, size): the letter's advance in px.
    """
    positions, x = [], 0.0
    for index, letter in enumerate(text):
        positions.append((letter, x))
        x += advance(letter, size) + (tracking * size if index + 1 < len(text) else 0)
    return positions, x


def card_size(text, advance, tracking=CARD_TRACKING, largest=CARD_SIZE):
    """The card's font size: `largest` (CARD_SIZE in the video), or smaller to fit.

    Smaller (whole px) when the text would be wider than CARD_MAX_WIDTH.
    """
    size = largest
    while size > 24 and letter_positions(text, size, tracking, advance)[1] > CARD_MAX_WIDTH:
        size -= 1
    return size


def card_baseline(size, cap_height=CAP_HEIGHT):
    """The card's baseline: its capitals centred top to bottom."""
    return round((HEIGHT + cap_height * size) / 2)


def strip_layout(rows):
    """Where the rows of the strip along the bottom go: (strip top, [baseline of each row]).

    (strip top, [baseline of each row]) for the strip along the bottom: DETAIL_LINE_SPACING apart,
    with STRIP_TITLE_GAP more after the strip's title when people follow it. rows: [(text, bold)]
    (strip_rows).
    """
    capitals = round(CAP_HEIGHT * DETAIL_SIZE)
    offsets, offset = [], 0
    for index in range(len(rows)):
        if index:
            offset += DETAIL_LINE_SPACING + (STRIP_TITLE_GAP if rows[index - 1][1] else 0)
        offsets.append(offset)
    top = HEIGHT - (STRIP_PADDING + capitals + offset + STRIP_PADDING + STRIP_DESCENT)
    return top, [top + STRIP_PADDING + capitals + o for o in offsets]


# -- the cards as images (Pillow)
class Letters:
    """One font file at any size, for measuring and drawing.

    One font file at any size, for measuring and drawing single letters, or (shaped=True) whole
    strings shaped with HarfBuzz (raqm; libraqm0 on the hub; where it's missing, e.g. a Mac's
    Pillow, the plain layout: no alternates).
    """

    def __init__(self, fonts_dir, font=FONT, shaped=False):
        from PIL import ImageFont, features         # only where titles are rendered (python3-pil on the hub)
        self.ImageFont = ImageFont
        self.path = os.path.join(fonts_dir, font)
        self.shaped = shaped and features.check("raqm")
        self.layout = ImageFont.Layout.RAQM if self.shaped else ImageFont.Layout.BASIC
        self.fonts = {}
        self.widths = {}

    def font(self, size):
        """The font at this size, loaded once."""
        if size not in self.fonts:
            self.fonts[size] = self.ImageFont.truetype(self.path, size, layout_engine=self.layout)
        return self.fonts[size]

    def words(self, text, size):
        """A string shaped word by word: ([(word, x)], its width).

        [(word, x)] and the width of a shaped string, word by word: each word is shaped on its own
        and the spaces are plain advances, as Chrome's canvas does (it shapes and caches words
        separately), so the alternates the preview shows are the ones rendered. Measured at 100x the
        size, as advance.
        """
        big = self.font(size * MEASURE_SCALE)
        space = big.getlength(" ") / MEASURE_SCALE
        placed, x = [], 0.0
        for index, word in enumerate(text.split(" ")):
            if index:
                x += space
            if word:
                placed.append((word, x))
                x += big.getlength(word) / MEASURE_SCALE
        return placed, x

    def text_width(self, text, size):
        """A shaped string's width in px (word by word, see words)."""
        return self.words(text, size)[1]

    def advance(self, letter, size):
        """A letter's width at this size."""
        key = (letter, size)
        if key not in self.widths:
            self.widths[key] = self.font(size * MEASURE_SCALE).getlength(letter) / MEASURE_SCALE
        return self.widths[key]


def _colour(hex_colour):
    return tuple(int(hex_colour[i:i + 2], 16) for i in (1, 3, 5))


def _text_layer(letters, rows, box, colour):
    """An RGBA image of the box (x, y, w, h) with each row's letters in `colour`.

    rows: [(text, size, tracking, x of the row, baseline)], picture coordinates.
    """
    from PIL import Image, ImageDraw
    x0, y0, w, h = box
    mask = Image.new("L", (w, h), 0)
    draw = ImageDraw.Draw(mask)
    for text, size, tracking, row_x, baseline in rows:
        if letters.shaped:                          # word by word, the alternates chosen by HarfBuzz
            for word, x in letters.words(text, size)[0]:
                draw.text((row_x + x - x0, baseline - y0), word, fill=255, font=letters.font(size), anchor="ls")
            continue
        positions, _ = letter_positions(text, size, tracking, letters.advance)
        for letter, x in positions:
            if not letter.isspace():
                draw.text((row_x + x - x0, baseline - y0), letter, fill=255, font=letters.font(size), anchor="ls")
    layer = Image.new("RGBA", (w, h), _colour(colour) + (0,))
    layer.putalpha(mask)
    return layer


def card_image(letters, text, colour, tracking=CARD_TRACKING, cap_height=CAP_HEIGHT, largest=CARD_SIZE):
    """(image, x, y): a centred card's text, cropped to its box, or None for no text.

    largest: the size before a long text is made smaller (the YouTube thumbnail's is bigger).
    """
    if not text:
        return None
    if letters.shaped:                              # "Brockley Live": a fixed text, always fits
        size, width = CARD_SIZE, letters.text_width(text, CARD_SIZE)
    else:
        size = card_size(text, letters.advance, tracking, largest)
        _, width = letter_positions(text, size, tracking, letters.advance)
    row_x = (WIDTH - width) / 2
    baseline = card_baseline(size, cap_height)
    x0, y0 = max(0, int(row_x) - 16), baseline - int(size * 1.1)
    box = (x0, y0, min(WIDTH, int(row_x + width) + 16) - x0, int(size * 0.45) + int(size * 1.1))
    return _text_layer(letters, [(text, size, tracking, row_x, baseline)], box, colour), x0, y0


def strip_image(bold_letters, people_letters, rows):
    """The strip along the bottom with its rows: (image, x, y), or None for no rows.

    (image, x, y): the strip along the bottom with its rows ([(text, bold)], strip_rows),
    left-aligned: the title in bold_letters, the people in people_letters; or None for no rows.
    """
    if not rows:
        return None
    from PIL import Image
    top, baselines = strip_layout(rows)
    box = (0, top, WIDTH, HEIGHT - top)
    strip = Image.new("RGBA", box[2:], (0, 0, 0, round(255 * STRIP_ALPHA)))
    for (text, bold), baseline in zip(rows, baselines):
        letters = bold_letters if bold else people_letters
        size = DETAIL_SIZE
        _, width = letter_positions(text, size, 0, letters.advance)
        if width > DETAIL_MAX_WIDTH:                      # a very long line: smaller, as the cards
            size = max(16, int(size * DETAIL_MAX_WIDTH / width))
        strip = Image.alpha_composite(strip, _text_layer(letters, [(text, size, 0, DETAIL_LEFT, baseline)], box, CREAM))
    return strip, 0, top


# -- timing
def _ramp(t, start, length):
    return min(1.0, max(0.0, (t - start) / length))


def opacities_at(title, t):
    """How visible each layer is at t seconds into the video.

    How visible each layer is at t seconds into the video, as the filter graph fades them (linear):
    {"black", "brand", "title", "strip"}. The editor's preview follows these.
    """
    if not is_shown(title):
        return {"black": 0.0, "brand": 0.0, "title": 0.0, "strip": 0.0}
    out_start, out = TITLE_OUT
    strip_out = details_end_s(title) - DETAILS_FADE
    return {
        "black": 1.0 - _ramp(t, *VIDEO_IN),
        "brand": _ramp(t, *BRAND_IN) * (1.0 - _ramp(t, *BRAND_OUT)),
        "title": _ramp(t, *TITLE_IN) * (1.0 - _ramp(t, out_start, out)) if title_text(title) else 0.0,
        "strip": _ramp(t, DETAILS_IN, DETAILS_FADE) * (1.0 - _ramp(t, strip_out, DETAILS_FADE))
        if strip_rows(title) else 0.0,
    }


# -- the filter graph
def fade_chain(start_in, fade_in, start_out, fade_out):
    """Alpha fades in and out for a looped card (seconds from the start of the video)."""
    return ("fade=t=in:st=%.4f:d=%.4f:alpha=1,fade=t=out:st=%.4f:d=%.4f:alpha=1,trim=end=%.4f"
            % (start_in, fade_in, start_out, fade_out, start_out + fade_out))


def sequence_cards(title, work_dir, fonts_dir):
    """The cards as PNG files in work_dir, in drawing order: [(path, x, y, fade_chain)]."""
    letters = Letters(fonts_dir)
    out_start, out = TITLE_OUT
    cards = [
        ("title-brand.png", card_image(Letters(fonts_dir, BRAND_FONT, shaped=True), BRAND_TEXT, CREAM, BRAND_TRACKING,
                                       BRAND_CAP_HEIGHT), fade_chain(BRAND_IN[0], BRAND_IN[1], BRAND_OUT[0],
                                                                     BRAND_OUT[1])),
        ("title-title.png", card_image(letters, title_text(title), title.get("colour") or CREAM),
         fade_chain(TITLE_IN[0], TITLE_IN[1], out_start, out)),
        ("title-strip.png", strip_image(letters, Letters(fonts_dir, PEOPLE_FONT), strip_rows(title)),
         fade_chain(DETAILS_IN, DETAILS_FADE, details_end_s(title) - DETAILS_FADE, DETAILS_FADE)),
    ]
    placed = []
    for name, made, fades in cards:
        if made is None:
            continue
        image, x, y = made
        path = os.path.join(work_dir, name)
        image.save(path)
        placed.append((path, x, y, fades))
    return placed


def sequence_graph(graph, extra_inputs, title, work_dir, fonts_dir, fps):
    """The filter graph with the title sequence: (extra_inputs, graph).

    The filter graph (ending in [video], or None) with the title sequence: black, then the video
    fading in, with the cards on top. Returns (extra_inputs, graph). Each card is a one-frame PNG
    input looped by the loop filter (no -loop: a looping image input made ffmpeg decode copies
    ahead, 2026-11-16), trimmed when it's gone.
    """
    first = 2 + sum(1 for part in extra_inputs if part == "-i")
    cards = sequence_cards(title, work_dir, fonts_dir)
    chains = [(graph[:-len("[video]")] + "[looked]") if graph else "[0:v]null[looked]",
              "[looked]fade=t=in:st=%.4f:d=%.4f[seq0]" % VIDEO_IN]
    for index, (path, x, y, fades) in enumerate(cards):
        extra_inputs = extra_inputs + ["-i", path]
        chains.append("[%d:v]format=rgba,loop=loop=-1:size=1,setpts=N/%d/TB,%s[card%d]"
                      % (first + index, fps, fades, index))
        chains.append("[seq%d][card%d]overlay=x=%d:y=%d:format=auto:eof_action=pass[seq%d]"
                      % (index, index, x, y, index + 1))
    chains[-1] = chains[-1][:chains[-1].rindex("[")] + "[video]" if cards else chains[-1].replace("[seq0]", "[video]")
    return extra_inputs, ";".join(chains)
