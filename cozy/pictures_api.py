r"""PICTURES in Bois D'Arc Design (Joe 10-20: "we might not have Adobe much longer so we need to get something that does a good job of doing the
pictures"). Local, free, OK-to-sell pictures on AREA51's RTX 3090 (its own hidden ComfyUI, reached over the tailnet): fast drafts
(Z-Image Turbo) -> pick -> full quality (Qwen-Image 2512); edits of Joe's photo or sketch (Qwen-Image-Edit 2511). All Apache-2.0.
Saved in /path/to/shop-drive\1 Joes Folder\Our Cozy Shop\Pictures\<date> with prompt, model, licence and OK-to-sell; one click on to
Cozy Create (relief -> gate), Hi3D, or Picture Trace. Grok Imagine stays a manual extra in Joe's own browser (pictures_grok).

  pictures_presets   styles (carving picture, panel, product photo in a room, sign, texture tile, line art), motifs, rooms, edits
  pictures_prompt    the words a style + motif + subject make (to read or change before drafting)
  pictures_status    the picture engine and the 3090 (nothing is started)
  pictures_drafts    JOB: n fast drafts, seeds kept
  pictures_final     JOB: full quality from a draft (same prompt + seed) or from words
  pictures_edit      JOB: Joe's photo / sketch -> clay relief picture, restyle, background off, into a styled room
  pictures_list      the pictures made (newest first)
  pictures_item      one picture's record
  pictures_use       a picture -> Cozy Create relief / Hi3D / Picture Trace (cropped to the carving first)
  pictures_sheet     a contact sheet of pictures (ids or a day) into a folder
  pictures_grok      how to use Joe's own Grok account by hand (no key, no purchase)"""
from .core.api import COMMANDS, UI, Cozy

PANEL = ("Pictures", None)


def _attach(fn, kind, job=False):
    fn.cozy_kind = kind
    if job:
        fn.cozy_job = True
    COMMANDS[fn.__name__] = fn
    setattr(Cozy, fn.__name__, fn)
    UI[fn.__name__] = PANEL
    return fn


def pictures_presets(self):
    """the picture styles, motifs, rooms and edit modes (labels in Joe's words) + the models and their licences"""
    from .pictures import presets, workflows as wf
    out = presets.catalog()
    out["models"] = {k: dict(label=m["label"], licence=m["licence"], source=m["source"], ok_to_sell=m["ok_to_sell"])
                     for k, m in wf.MODELS.items()}
    out["aspects"] = sorted(wf.ASPECTS)
    return out


def pictures_prompt(self, style="relief", subject="", motif="none", text="", room="", edit=""):
    """the words a preset makes (edit = an edit mode instead: to_relief / restyle / remove_bg / in_room / free)"""
    from .pictures import presets
    if edit:
        return dict(prompt=presets.build_edit(edit, subject, room))
    return dict(prompt=presets.build(style, subject, motif, text, room), aspect=presets.STYLES[style]["aspect"])


def pictures_status(self):
    """is the picture engine on Area51's 3090 running, how full is the card (nothing is started)"""
    from .pictures import comfy, store
    st = comfy.status()
    st["folder"] = store.root()
    return st


def pictures_drafts(self, style="relief", subject="", motif="none", text="", room="", prompt="", aspect="", n=4, seed=""):
    """JOB: n fast drafts (Z-Image Turbo, ~20 s each on the 3090), seeds kept; pick one for pictures_final"""
    from .pictures import core
    return core.drafts(self, prompt or None, style, subject, motif, text, room, aspect, n, seed)


def pictures_final(self, from_id="", prompt="", seed="", aspect="", style="", subject="", motif="none", text="", room="", steps=""):
    """JOB: one full-quality picture (Qwen-Image 2512, ~2 min) from a draft's prompt + seed, or from words"""
    from .pictures import core
    return core.final(self, from_id, prompt or None, seed, aspect, style, subject, motif, text, room, int(steps) if steps else None)


def pictures_edit(self, pictures, mode="to_relief", extra="", room="", seed="", steps="", mine=True):
    """JOB: Joe's photo or sketch (paths or picture ids, 1-3, one per line) -> to_relief / restyle / remove_bg / in_room / free
    (Qwen-Image-Edit 2511, ~2 min). mine = the starting picture is Joe's own (else the result is marked NOT to sell)"""
    from .pictures import core
    return core.edit(self, pictures, mode, extra, room, seed, int(steps) if steps else None, mine)


def pictures_list(self, day="", kind="", limit=60):
    """the pictures made, newest first (day = MM-DD-YYYY, kind = draft / final / edit)"""
    from .pictures import store
    recs = store.listing(day, int(limit), kind)
    return dict(folder=store.root(), count=len(recs), pictures=recs)


def pictures_item(self, picture_id):
    """one picture's record: prompt, model, seed, licence, OK to sell, file"""
    from .pictures import store
    return store.item(picture_id)


def pictures_use(self, picture_id, to="relief", width_in=8.0, depth_in=0.25, crop=True, box="", name=""):
    """a picture -> relief (Cozy Create, Marigold, free -> heightmap gate -> library) / hi3d (Cozy Create's Hi3D, 1 credit, only when
    Joe's budget allows) / trace (the window's Trace Picture) / create (open Cozy Create). Cropped to the carving first"""
    from .pictures import core
    from .units import parse
    return core.use(self, picture_id, to, float(parse(width_in)), float(parse(depth_in)), crop, box or None, name or None)


def pictures_sheet(self, ids="", day="", out="", title="Bois D'Arc Design pictures"):
    """a contact sheet (each picture with model, seed, licence) of picture ids (one per line) or a whole day -> out (.jpg)"""
    import os
    from .pictures import store
    recs = [store.item(i.strip()) for i in ids.replace(";", "\n").splitlines() if i.strip()] if ids else store.listing(day, 60)
    out = out or os.path.join(store.root(), day or "sheets", "contact sheet.jpg")
    return dict(sheet=store.sheet(recs, out, title), count=len(recs))


GROK = dict(
    what="Grok Imagine (xAI) in Joe's own browser, signed in with his own X / Grok account - a manual extra, not wired into Bois D'Arc Design.",
    steps=[
        "Open grok.com (or the Grok app) in your normal browser and sign in yourself.",
        "Pick Imagine. Paste the words from Bois D'Arc Design's PICTURES panel (Copy the words) - the carving-picture words work there too.",
        "Ask for a wide (16:9) picture. Make a few, keep the best.",
        "Save it to /path/to/shop-drive\\1 Joes Folder\\Our Cozy Shop\\Pictures\\<date>\\ (any name).",
        "In PICTURES, use 'Add a picture I made' to give it a record (marked 'Grok - check terms before selling'), then send it on "
        "to Cozy Create / Hi3D / Trace like any other.",
    ],
    rules=["No API key, no purchase, no automation of Joe's account - Joe drives Grok himself.",
           "Selling: xAI's consumer terms (x.ai/legal/terms-of-service, the Content / Outputs part) decide what Joe may do with "
           "Grok pictures, and they have changed several times (2025, June 2026, again since). Their page refuses automated "
           "reading, so it was NOT checked for you: read it once yourself (Joe to confirm). A trial / beta feature may be "
           "personal, non-commercial use only. Until then Grok pictures are marked 'check terms before selling'. The local "
           "pictures are Apache-2.0 models on Joe's own machine: OK to sell.",
           "Use Grok when the local pictures miss a subject (a likeness, a very particular animal pose) - the local route is the default."],
)


def pictures_grok(self):
    """how Joe can use his own Grok account (Grok Imagine in his browser) as a manual extra - no API key, no purchase"""
    return GROK


def pictures_add(self, path, source="grok", prompt="", subject=""):
    """give a picture Joe made elsewhere (Grok Imagine, his camera, a sketch scan) a record in Pictures so it can be sent on.
    source: grok / photo / sketch / other. Copied into today's Pictures folder (the original stays where it is)"""
    import os
    from .pictures import store
    if not os.path.isfile(path):
        raise FileNotFoundError(path)
    if source not in ("grok", "photo", "sketch", "other"):
        raise ValueError("source: grok / photo / sketch / other")
    from PIL import Image, ImageOps
    import io
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im)                    # a phone photo stands the right way up
        b = io.BytesIO()
        im.convert("RGBA" if "A" in im.getbands() or "transparency" in im.info else "RGB").save(b, "PNG")
    mine = source in ("photo", "sketch")
    meta = dict(kind="added", prompt=prompt, subject=subject or os.path.splitext(os.path.basename(path))[0], seed=None,
                model={"grok": "Grok Imagine (Joe's account, by hand)", "photo": "Joe's photo", "sketch": "Joe's sketch"}.get(source, "added"),
                licence={"grok": "xAI consumer terms - Joe to confirm", "photo": "Joe's own", "sketch": "Joe's own"}.get(source, "unknown"),
                ok_to_sell=mine, source=source, original=path,
                licence_note="Joe's own picture" if mine else "check the terms of where it came from before selling", by=self.caller)
    return store.save(b.getvalue(), meta)


_attach(pictures_presets, "read")
_attach(pictures_prompt, "read")
_attach(pictures_status, "read")
_attach(pictures_drafts, "job", True)
_attach(pictures_final, "job", True)
_attach(pictures_edit, "job", True)
_attach(pictures_list, "read")
_attach(pictures_item, "read")
_attach(pictures_use, "shop")
_attach(pictures_sheet, "shop")
_attach(pictures_grok, "read")
_attach(pictures_add, "shop")
