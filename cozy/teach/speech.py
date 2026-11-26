"""Esme teach mode (M3b): her narration, local and free - Kokoro af_bella, the same voice as her shop voice (esme_voice).
Speech pace 1.0 (Joe 9-9: slowed speech sounds robotic; slow the mouse and pause between steps instead)."""
import hashlib
import os
import wave

import numpy as np

KOKORO = (r"/path/to/workspace\Claude\voice\kokoro-v1.0.onnx", r"/path/to/workspace\Claude\voice\voices-v1.0.bin")
VOICE, SPEED = "af_bella", 1.0
_K = []


def _kokoro():
    if not _K:
        from kokoro_onnx import Kokoro
        _K.append(Kokoro(*KOKORO))
    return _K[0]


def say_wav(text, folder):
    """Render `text` once (cached by its words) -> (wav path, seconds)."""
    os.makedirs(folder, exist_ok=True)
    key = hashlib.sha1(f"{VOICE}|{SPEED}|{text}".encode()).hexdigest()[:16]
    path = os.path.join(folder, f"say_{key}.wav")
    if not os.path.exists(path):
        samples, rate = _kokoro().create(text, voice=VOICE, lang="en-us", speed=SPEED)
        pcm = (np.clip(samples, -1, 1) * 32767).astype("<i2")
        import io
        from .. import safefile as SF
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(pcm.tobytes())
        SF.save_bytes(path, buf.getvalue())                 # (T3d: the one safe save)
    with wave.open(path) as w:
        return path, w.getnframes() / w.getframerate()


# ------------------------------------------------------------------ Why lines as Esme says them
_NUM = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight", 9: "nine", 10: "ten", 11: "eleven",
        12: "twelve", 13: "thirteen", 14: "fourteen", 15: "fifteen", 16: "sixteen"}
_DEN = {2: ("half", "halves"), 4: ("quarter", "quarters"), 8: ("eighth", "eighths"), 16: ("sixteenth", "sixteenths"),
        32: ("thirty-second", "thirty-seconds"), 3: ("third", "thirds")}


def _fraction(n, d):
    if d not in _DEN or n not in _NUM:
        return f"{n} over {d}"
    one, many = _DEN[d]
    if n == 1:
        return ("an " if one[0] in "aeiou" else "a ") + one if d != 2 else "half"
    return f"{_NUM[n]} {many}"


def _decimal(digits):
    """.03 -> 30 thousandths, .3 -> 3 tenths (how the shop says them)."""
    if len(digits) == 1:
        return f"{int(digits)} tenths"
    return f"{int(digits.ljust(3, '0')[:3])} thousandths"


def spoken(text):
    """A Why line written for the screen -> words for Esme: fractions and tool numbers in words, the bracketed asides out."""
    import re
    t = re.sub(r"\s*\([^)]*\)", "", text)                                  # (wardrobe V01-V05), (Joe 10-11): on screen only
    # T2 1/4 upcut -> tool 2, the quarter inch upcut
    t = re.sub(r"\bT(\d+) (\d+)/(\d+) ", lambda m: f"tool {m.group(1)}, the "
               f"{_fraction(int(m.group(2)), int(m.group(3))).split(' ', 1)[-1] if int(m.group(2)) == 1 else _fraction(int(m.group(2)), int(m.group(3)))} inch ", t)
    t = re.sub(r"\bT(\d+)\b", lambda m: f"tool {m.group(1)},", t)
    t = re.sub(r"(\d+)-(\d+)/(\d+)", lambda m: f"{m.group(1)} and {_fraction(int(m.group(2)), int(m.group(3)))}", t)
    t = re.sub(r"\b(\d+)/(\d+)\b", lambda m: _fraction(int(m.group(1)), int(m.group(2))), t)
    t = re.sub(r"\b0?\.(\d+)\b", lambda m: _decimal(m.group(1)), t)
    t = re.sub(r"(tenths|thousandths) in\b", r"\1 of an inch", t)
    t = re.sub(r"(\d) in\b", r"\1 inch", t)
    t = t.replace(" - ", ", ").replace(": ", ", ").replace(";", ",")
    t = re.sub(r",\s*,", ",", t)
    return re.sub(r"\s+", " ", t).strip()
