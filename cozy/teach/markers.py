"""Export Esme lesson steps as Resolve markers, subtitles, and chapters."""

import json
import math
from pathlib import Path
import textwrap


def _check_fps(fps):
    if not isinstance(fps, int) or fps <= 0:
        raise ValueError("fps must be a positive integer")


def _frame_number(seconds, fps):
    whole_seconds = math.floor(seconds)
    frames = round((seconds - whole_seconds) * fps)
    return whole_seconds * fps + frames


def _frame_timecode(frame, fps):
    frame += 3600 * fps
    seconds, frames = divmod(frame, fps)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}:{frames:02d}"


def _single_line(text):
    return " ".join(str(text).split())


def tc(seconds, fps=30) -> str:
    """Return non-drop timecode with a 01:00:00:00 record start."""
    _check_fps(fps)
    return _frame_timecode(_frame_number(seconds, fps), fps)


def edl(steps, fps=30, title="Esme lesson") -> str:
    """Return a CMX 3600 EDL suitable for Resolve timeline markers."""
    _check_fps(fps)
    events = []

    for index, step in enumerate(steps, start=1):
        name = _single_line(step["title"])
        color = "Blue"
        if name.startswith(("Generate", "Publish")):
            color = "Green"
        if index == 1:
            color = "Purple"

        frame = _frame_number(step["t"], fps)
        start = _frame_timecode(frame, fps)
        stop = _frame_timecode(frame + 1, fps)
        duration = max(1, round((step["end"] - step["t"]) * fps))

        events.append(
            f"{index:03d}  001      V     C        "
            f"{start} {stop} {start} {stop}  \n"
            f" |C:ResolveColor{color} "
            f"|M:{step['n']} {name} |D:{duration}"
        )

    header = f"TITLE: {_single_line(title)}\nFCM: NON-DROP FRAME\n\n"
    return header + "\n\n".join(events) + ("\n" if events else "")


def _srt_time(milliseconds):
    seconds, milliseconds = divmod(milliseconds, 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{milliseconds:03d}"


def srt(steps) -> str:
    """Wrap narration into two-line cues, timed by their character counts."""
    cues = []

    for step in steps:
        narration = _single_line(step.get("say", ""))
        if not narration:
            continue

        lines = textwrap.wrap(
            narration,
            width=42,
            break_long_words=True,
            break_on_hyphens=False,
        )
        groups = [lines[i:i + 2] for i in range(0, len(lines), 2)]
        weights = [len(" ".join(group)) for group in groups]
        total_weight = sum(weights)

        start_ms = round(step["t"] * 1000)
        end_ms = round(step["end"] * 1000)
        duration_ms = end_ms - start_ms
        elapsed_weight = 0
        cue_start = start_ms

        for group, weight in zip(groups, weights):
            elapsed_weight += weight
            cue_end = start_ms + round(
                duration_ms * elapsed_weight / total_weight
            )
            cues.append(
                f"{len(cues) + 1}\n"
                f"{_srt_time(cue_start)} --> {_srt_time(cue_end)}\n"
                + "\n".join(group)
            )
            cue_start = cue_end

    return "\n\n".join(cues) + ("\n" if cues else "")


def _chapter_time(seconds):
    hours, remainder = divmod(seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{seconds:02d}"
    return f"{minutes}:{seconds:02d}"


def chapters(steps) -> str:
    """Return chapters, retaining the earliest eligible step boundaries.

    Short steps belong to the preceding chapter. The first chapter always
    starts at zero. No additional boundaries or chapter names are invented.
    """
    steps = list(steps)
    if not steps:
        return ""

    selected = [(0, _single_line(steps[0]["title"]))]

    for step in steps[1:]:
        if step["end"] - step["t"] < 10:
            continue

        start = math.floor(step["t"])
        if start - selected[-1][0] >= 10:
            selected.append((start, _single_line(step["title"])))

    # The final chapter also needs ten seconds of video after its start.
    video_end = math.floor(max(step["end"] for step in steps))
    while len(selected) > 1 and video_end - selected[-1][0] < 10:
        selected.pop()

    return "".join(
        f"{_chapter_time(start)} {name}\n"
        for start, name in selected
    )


def write_all(steps, folder, stem, fps=30):
    """Write all exports and return Paths keyed by edl/srt/chapters/steps."""
    steps = list(steps)
    contents = {
        "edl": edl(steps, fps=fps),
        "srt": srt(steps),
        "chapters": chapters(steps),
        "steps": json.dumps(steps, indent=1, ensure_ascii=False) + "\n",
    }

    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    paths = {
        "edl": folder / f"{stem}.edl",
        "srt": folder / f"{stem}.srt",
        "chapters": folder / f"{stem}_chapters.txt",
        "steps": folder / f"{stem}_steps.json",
    }

    for key, path in paths.items():
        newline = "\r\n" if key == "edl" else "\n"
        with path.open("w", encoding="utf-8", newline=newline) as stream:
            stream.write(contents[key])

    return paths
