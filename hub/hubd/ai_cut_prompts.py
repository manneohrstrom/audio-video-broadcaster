"""The AI cut's prompts and settings (docs/smart-cut.md).

Standard library, and footage.py.

Three layers (user, 2026-12-25: a versatile editor, and a note per cut "just like working with a
real life editor"):
  - the direction (in the settings, the user's to change): the editor. How to listen and what
    good cutting is, in no particular style;
  - the note for one cut (typed when pressing Smart cut): its style. It wins over the direction;
  - a fixed part owned here: what data comes with it, what the hub does with the cuts, and what
    the answer must hold. Facts, not taste.
Both may use {{placeholders}}, filled from the song (fill()). The answer's shape is also
enforced by Gemini's structured output (LISTEN_SCHEMA, edit_schema()).

The listening never sees the note, so one listening serves cuts in any style.
"""
import copy
import re

import footage

PLACEHOLDERS = {
    "song_name": "the song's name",
    "take_name": "the take's name (or its id)",
    "song_length": "the bounce's length, m:ss",
    "video_start": "where in the recording the video starts, m:ss.s",
    "video_end": "where in the recording the video ends, m:ss.s",
    "bars": "where each bar starts, from the beat tracker",
    "video_kept": "the part of the video that is kept, when its start or end is set in the editor",
    "dissolve": "what a cut looks like: the song's dissolve, or a hard cut",
    "cameras": "the camera table: id, name, what it shows, shot, mount, when it has a picture, note",
}
PLACEHOLDER = re.compile(r"\{\{\s*([a-z_]+)\s*\}\}")

DEFAULT_LISTEN_DIRECTION = """You are a film editor, listening to a recording before you cut the pictures to it: "{{song_name}}", played live \
in the studio by a small group. The music is improvised; tempo and feel shift on purpose. You don't know yet what \
style the cut will have, so note what any cut could need.

Listen to the whole recording and describe what happens:

1. Form. Split the recording into sections (chatter, intro, head, each solo, trading, breakdown, vamp, head out, \
ending...). For each: when it starts and ends, what it is, and who leads. Where the music clearly changes character \
inside a section, split it there.
2. Character. How each section feels and where it's going: how intense and how busy it is, its mood (tender, playful, \
brooding, joyful...), how it moves (still, floating, laid back, driving...), and whether it builds, holds or lets go. \
Compare the sections with each other, so it's clear which are this song's quietest and biggest.
3. Each instrument, all the way through: what it is doing (soloing, comping, walking, playing the melody, \
laying out, fills, backing figures...) with a prominence from 0 (absent) to 3 (clearly in front). \
Say when the bass or the drums do something out of their usual role (a pedal point, a fill, a break, a change of \
feel, a short solo phrase).
4. Moments: short events worth a camera, timed as exactly as you can, and who to look at: a big fill, an ensemble \
hit, a drop, the band coming in, a climax, a quote, a call and its answer, a held last chord, a laugh."""

DEFAULT_EDIT_DIRECTION = """Now cut the pictures. You are an experienced editor of music films: concert films, studio sessions, music videos. \
You can cut hard and fast, long and fluid, warm and relaxed, or anything between, and you choose what serves this \
music and what you're asked for.

The style comes from the note for this cut, if there is one below. Read it as an editor reads a director's note: \
work out what it's after and carry that through everything, the pace, the choice of shots, the moves, the opening and \
the ending, not only the words it uses. A style is more than a pace. A cinematic cut and a homemade, do-it-yourself one can be \
equally slow: they differ in which cameras they favour, how composed or casual the order of shots is, how much the \
picture moves, and whether the talk before and after the music is part of the film. Those are two examples, not a \
list to choose from. Where the note differs from what's here, the note wins. Without a note, take the style from the \
character of the music itself.

Before you cut, decide the pace: how long a shot is where this cut is calmest, and where it's busiest. As a feel for \
it: under 2 s is a burst, for a few shots at most; 2-3 s is urgent, 4-7 s keeps things moving, 8-15 s is relaxed, and \
longer is a deliberate hold.

Good cutting, in any style:

- Every cut has a reason you could name: a new phrase, a new leader, an entrance, a hit, an answer. When nothing asks for a cut, hold the shot.
- Hear what's coming. Be on the player as the phrase or the fill starts, not after it.
- Follow whoever leads. A solo belongs to its soloist: most of its pictures are of them, from more than one angle if \
there is one. But show people playing together too: who's listening, answering, locking in. The players who \
accompany are most worth seeing when they do something, or when there's time to watch them.
- Don't stay on a player who isn't playing.
- Give the pace a shape that follows the music's. Vary the lengths; a long row of equal shots feels mechanical.
- Make each shot differ from the one before in its size, its player or both, and don't fall into a fixed order of cameras.
- Keep the viewer at home in the room: show the whole band early on, when everyone comes in, and now and then after \
a run of closer shots.
- A camera's note in the table is an instruction about that camera. Use the others as widely as the style allows.
- Think about the first picture and the last one: how the video draws you in, and how it lets you go."""

LISTEN_FIXED = """

---
The recording is attached: "{{song_name}}", {{song_length}} long. Give every time in seconds from the start \
of the recording, to one decimal. Where each bar starts (bar=minutes:seconds), from an automatic beat tracker \
that can be off in rubato passages:

{{bars}}

Answer in the JSON format asked for: the instruments you hear, the sections (character: how it feels and where it's \
going, in a short phrase; notes: anything else worth knowing), each instrument's activity and the moments. If you're \
unsure about something, say so in the notes rather than guessing."""

# Only facts here: what there is to cut with, what the hub does with a cut, the answer's format.
# Taste belongs in the direction above, and the style of one cut in its note.
EDIT_FIXED = """

---
There is video from {{video_start}} to {{video_end}} of the recording: cut only within that.{{video_kept}} \
What each camera shows, and in "picture" when it has one: a camera can stop part of the way \
through, and outside those times there is nothing to show, so a shot on it must end before its picture does. \
"stutters" is where it dropped some frames: usable, but another camera is better there if it serves the music as well.

{{cameras}}

You hear the recording but don't see the pictures: this table is all that is known about them. Choose by what you hear \
and what each camera shows, and don't count on a look, a smile or a gesture being there.

How your cuts are made into the video:
- Each cut starts a shot that runs until the next cut; the first starts the video and the last runs until its end.
- {{dissolve}}
- A cut goes onto the nearest start of a bar, if one is within about a second, so give it as that bar's time and land \
"bar". For an accent, a drop or an entrance that isn't at the start of a bar, say land "hit": it goes onto the nearest \
beat instead. For two cuts inside one bar, the one that isn't at its start is a "hit" too.
- A cut less than 1 s after the one before it is left out, and the same camera twice in a row is one shot.
- The cameras are fixed. A move is made in the edit: a smooth zoom or drift over the whole shot. \
strength says how much: "subtle" 4 % (felt more than seen), "clear" 8 %, "strong" 12 % (plainly visible); less of it in a \
shot shorter than 4 s. "in" pushes in on the middle of the picture, where the player is in a close or medium shot; \
"out" pulls back from it; "left" and "right" drift sideways; "none" keeps it still (any strength).

Answer in the JSON format asked for: the cuts in time order, with time_s: seconds from the start of the recording, as in \
your listening; land: "bar" or "hit"; camera: one of the ids above; why: the reason in a few words; move and \
strength: as above. Then a summary of two or three lines, as you'd tell the director: how you read the note (or the music, \
if there was none), and the pace and moves you chose for it."""

# Thinking: one setting for every model. Gemini 3 and later take a level; Gemini 2.5 a token budget.
THINKING_LEVELS = ("default", "minimal", "low", "medium", "high", "xhigh")
THINKING_BUDGETS_25 = {"minimal": 0, "low": 1024, "medium": 8192, "high": 24576, "xhigh": 32768}

DEFAULT_SETTINGS = {
    "model": "gemini-3-flash-preview",
    "thinking": "default",          # the model's own default
    "temperature": None,            # the model's own default (1.0; Google advises keeping it for Gemini 3)
    "max_output_tokens": 32768,     # per answer, thinking included
    "listen_direction": DEFAULT_LISTEN_DIRECTION,
    "edit_direction": DEFAULT_EDIT_DIRECTION,
}
DIRECTION_LONGEST = 20000


def validated_settings(settings):
    """The settings cleaned (missing ones from the defaults), or ValueError saying what is wrong."""
    if not isinstance(settings, dict):
        raise ValueError("settings must be an object")
    clean = copy.deepcopy(DEFAULT_SETTINGS)
    model = settings.get("model", clean["model"])
    if not isinstance(model, str) or not re.fullmatch(r"gemini[a-z0-9.\-]{1,60}", model):
        raise ValueError("the model must be a Gemini model id, like gemini-3-flash-preview")
    clean["model"] = model
    thinking = settings.get("thinking", "default")
    if thinking not in THINKING_LEVELS:
        raise ValueError("thinking must be one of %s" % ", ".join(THINKING_LEVELS))
    clean["thinking"] = thinking
    temperature = settings.get("temperature")
    if temperature is not None and (not isinstance(temperature, (int, float)) or not 0 <= temperature <= 2):
        raise ValueError("temperature must be 0-2, or empty for the model's own")
    clean["temperature"] = temperature
    longest = settings.get("max_output_tokens", clean["max_output_tokens"])
    if not isinstance(longest, int) or not 1024 <= longest <= 65536:
        raise ValueError("the longest answer must be 1024-65536 tokens")
    clean["max_output_tokens"] = longest
    for key in ("listen_direction", "edit_direction"):
        text = settings.get(key, clean[key])
        if not isinstance(text, str) or not text.strip() or len(text) > DIRECTION_LONGEST:
            raise ValueError("%s must be 1-%d characters" % (key.replace("_", " "), DIRECTION_LONGEST))
        unknown = sorted(set(PLACEHOLDER.findall(text)) - set(PLACEHOLDERS))
        if unknown:
            raise ValueError("unknown placeholder {{%s}} (known: %s)" % (unknown[0], ", ".join(sorted(PLACEHOLDERS))))
        clean[key] = text
    return clean


def generation_config(settings, schema):
    """Gemini's generationConfig for one call: JSON in this schema, thinking, temperature, length."""
    config = {"responseMimeType": "application/json", "responseJsonSchema": schema,
              "maxOutputTokens": settings["max_output_tokens"]}
    if settings["temperature"] is not None:
        config["temperature"] = settings["temperature"]
    thinking = settings["thinking"]
    if thinking != "default":
        if settings["model"].startswith("gemini-2."):
            budget = THINKING_BUDGETS_25[thinking]
            if budget == 0 and "pro" in settings["model"]:
                budget = 128                            # 2.5 Pro can't think less than this
            config["thinkingConfig"] = {"thinkingBudget": budget}
        else:
            config["thinkingConfig"] = {"thinkingLevel": thinking}
    return config


# ---------------------------------------------------------------- filling in the song

def clock(seconds):
    """93.4 -> "1:33.4"."""
    minutes, rest = divmod(max(0.0, seconds), 60)
    return "%d:%04.1f" % (minutes, rest)


def video_kept(trim_ns, range_ns, bounce_start_ns):
    """What the edit prompt says about the video's own start and end (set in the editor), or ""."""
    if not trim_ns:
        return ""
    start, end = [clock((range_ns[0] + at - bounce_start_ns) / 1e9) for at in trim_ns]
    return (" The finished video keeps only %s to %s of it: the picture on at %s is the one it opens with, "
            "and the last one before %s is the one it ends on. Cut the rest simply; nobody sees it." % (start, end, start, end))


def dissolve_text(dissolve_s):
    """The song's dissolve in words, for the prompt."""
    return ("Every cut is a dissolve of %g s." % dissolve_s if dissolve_s
            else "Every cut is a hard cut, with no dissolve.")


def bar_list(downbeats_s, per_line=8):
    """Where each bar starts, eight to a line: "1=0:00.2  2=0:02.9 ..."."""
    entries = ["%d=%s" % (i + 1, clock(t)) for i, t in enumerate(downbeats_s)]
    lines = ["  ".join(entries[i:i + per_line]) for i in range(0, len(entries), per_line)]
    return "\n".join(lines) or "(no bars found: cut on the music itself)"


STUTTERS_JOINED_S = 5.0      # dropped frames nearer than this are one stretch in the table


def picture_times(camera, range_ns, bounce_start_ns):
    """When the camera has a picture, and where it stutters, for the camera table.

    When the camera has a picture, for the table: "the whole video", or the times in the recording
    (as every time in the prompts), then where it stutters.
    """
    start, end = range_ns

    def times(sections):
        return ", ".join("%s-%s" % (clock((a - bounce_start_ns) / 1e9), clock((b - bounce_start_ns) / 1e9))
                         for a, b in sections)
    if footage.covers(camera, start, end):
        text = "the whole video"
    else:
        spans = footage.clipped(footage.spans_ns(camera), start, end)
        text = "only %s" % times(spans) if spans else "none"
    stutters = []
    for a, b in footage.clipped(camera["rough_sections_ns"], start, end):
        if stutters and a - stutters[-1][1] < STUTTERS_JOINED_S * 1e9:
            stutters[-1][1] = b
        else:
            stutters.append([a, b])
    return text + ("; stutters %s" % times(stutters) if stutters else "")


def camera_table(cameras, range_ns, bounce_start_ns):
    """The cameras as a table for the prompt. cameras: the editor project's (with tags)."""
    lines = ["| id | name | shows | shot | mount | picture | note |", "|---|---|---|---|---|---|---|"]
    for camera in cameras:
        tags = camera["tags"]
        mount = {"fixed": "fixed on the wall", "tripod": "phone on a tripod",
                 "handheld": "phone, handheld (it shakes)"}.get(camera.get("mount"), camera.get("mount") or "")
        lines.append("| %s | %s | %s | %s | %s | %s | %s |" % (
            camera["id"], camera["label"].replace("|", "/"), ", ".join(tags["shows"]) or "not said",
            tags["shot"] or "not said", mount,
            picture_times(camera, range_ns, bounce_start_ns), (tags["note"] or "").replace("|", "/")))
    return "\n".join(lines)


def fill(text, values):
    """{{name}} -> its value (unknown names are left as written)."""
    return PLACEHOLDER.sub(lambda match: values.get(match.group(1), match.group(0)), text)


EXTRA_LONGEST = 4000
EXTRA_HEADING = "\n\nTHE NOTE FOR THIS CUT:\n"


def validated_extra(text):
    """The note for one cut (typed when pressing Smart cut), cleaned; "" for none."""
    if text is None:
        return ""
    if not isinstance(text, str) or len(text) > EXTRA_LONGEST:
        raise ValueError("the note for this cut must be text of at most %d characters" % EXTRA_LONGEST)
    unknown = sorted(set(PLACEHOLDER.findall(text)) - set(PLACEHOLDERS))
    if unknown:
        raise ValueError("unknown placeholder {{%s}}" % unknown[0])
    return text.strip()


def prompts(settings, values, extra=""):
    """{"listen": ..., "edit": ...}: the full prompts as sent.

    extra: the note for this cut (user, 2026-11-28: "like a film editor would", "an even spread over
    the cameras"), after the settings' edit direction and before the hub's fixed part. Only the edit
    step gets it, so an earlier listening can still be reused.
    """
    edit = settings["edit_direction"] + (EXTRA_HEADING + extra if extra else "") + EDIT_FIXED
    return {"listen": fill(settings["listen_direction"] + LISTEN_FIXED, values), "edit": fill(edit, values)}


# ---------------------------------------------------------------- the answers' shapes

LISTEN_SCHEMA = {
    "type": "object",
    "properties": {
        "instruments": {"type": "array", "items": {"type": "string"}},
        "sections": {"type": "array", "items": {"type": "object", "properties": {
            "start": {"type": "number"}, "end": {"type": "number"}, "kind": {"type": "string"},
            "leader": {"type": "string"}, "character": {"type": "string"}, "notes": {"type": "string"}},
            "required": ["start", "end", "kind", "character"]}},
        "activity": {"type": "array", "items": {"type": "object", "properties": {
            "instrument": {"type": "string"}, "start": {"type": "number"}, "end": {"type": "number"},
            "doing": {"type": "string"}, "prominence": {"type": "integer", "minimum": 0, "maximum": 3}},
            "required": ["instrument", "start", "end", "doing"]}},
        "moments": {"type": "array", "items": {"type": "object", "properties": {
            "time": {"type": "number"}, "instrument": {"type": "string"}, "what": {"type": "string"}},
            "required": ["time", "what"]}},
    },
    "required": ["sections", "activity", "moments"],
}


LANDS = ("bar", "hit")                               # what a cut goes onto (ai_cut_place.py)
STRENGTHS = {"subtle": 0.35, "clear": 0.65, "strong": 1.0}      # a move's amount: 4, 8 or 12 % of zoom
MOVES = ("none", "in", "out", "left", "right")      # a shot's camera move (hub/ingest/camera_move.py)


def edit_schema(camera_ids):
    """The edit answer, with the camera ids as the only allowed cameras."""
    return {
        "type": "object",
        "properties": {
            "cuts": {"type": "array", "items": {"type": "object", "properties": {
                "time_s": {"type": "number"}, "land": {"type": "string", "enum": list(LANDS)},
                "camera": {"type": "string", "enum": list(camera_ids)},
                "why": {"type": "string"}, "move": {"type": "string", "enum": list(MOVES)},
                "strength": {"type": "string", "enum": list(STRENGTHS)}},
                "required": ["time_s", "land", "camera", "why", "move", "strength"]}},
            "summary": {"type": "string"},
        },
        "required": ["cuts", "summary"],
    }
