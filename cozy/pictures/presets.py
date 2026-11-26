"""Picture presets in our own words, matched to Joe's work (10-20-2026). A preset = a STYLE (what kind of picture) + a MOTIF (what is
carved / shown) + Joe's own subject words. The relief style is the Hi3D / Cozy Create input step: a clay picture seen straight on,
no texture, no grain, no colour, flat even light, a plain background - the same rules the 10-14 Firefly tests settled on."""

RELIEF_LOOK = ("3D clay render of a deep carved relief with full rounded sculpted volume, seen perfectly straight-on from the front, "
               "orthographic, no perspective, close-up so the carving fills the picture edge to edge, "
               "matte warm-gray clay, smooth surfaces with crisp edges, no texture, no wood grain, no color, "
               "soft even diffuse light from the front, plain flat light-gray background")

STYLES = {
    "relief": dict(
        label="Carving picture (clay relief, for Hi3D / Cozy Create)", aspect="16:9", uses=["cozy_create", "hi3d", "trace"],
        prompt="{subject}{motif}. " + RELIEF_LOOK + "."),
    "relief_panel": dict(
        label="Carved panel picture (clay relief with a flat border)", aspect="16:9", uses=["cozy_create", "hi3d"],
        prompt="A rectangular carved bas-relief panel of {subject}{motif}, raised from a flat field inside a simple flat border. "
               + RELIEF_LOOK + "."),
    "applique": dict(
        label="Free-standing applique / crest (no board behind it)", aspect="16:9", uses=["cozy_create", "hi3d", "trace"],
        prompt="A free-standing carved applique of {subject}{motif}, an onlay ornament cut out on its own outline: no background board, "
               "no panel, no frame, no shelf or ledge, nothing behind it. " + RELIEF_LOOK + "."),
    "product": dict(
        label="Product photo in a styled room (the picture sells the piece)", aspect="16:9", uses=[],
        prompt="Professional catalog photograph of {subject}{motif}, a handmade solid wood piece from a small family woodshop, "
               "standing in a styled {room}, warm natural window light, soft shadows, shallow depth of field, true wood color and grain, "
               "photorealistic, sharp focus on the piece, magazine quality"),
    "sign": dict(
        label="Sign mock-up (carved wooden sign)", aspect="3:1", uses=["trace"],
        prompt="Photograph of a carved solid wood sign that reads \"{text}\" in clear raised letters{motif}, {subject}, routed edge, "
               "warm stain with painted lettering, hanging on a rustic wall, photorealistic, the lettering spelled exactly as given"),
    "texture": dict(
        label="Texture tile (seamless carved pattern)", aspect="1:1", uses=["cozy_create"],
        prompt="Seamless tileable carved relief pattern of {subject}{motif}, top-down orthographic view, repeating evenly to all four "
               "edges, matte gray clay, no texture, no color, flat even light, no perspective"),
    "line_art": dict(
        label="Line art for tracing (black on white)", aspect="1:1", uses=["trace"],
        prompt="Clean black line drawing of {subject}{motif}, bold even outlines, no shading, no gray, pure white background, "
               "centered, vector style clip art"),
    "free": dict(label="My own words (no preset)", aspect="16:9", uses=["cozy_create", "trace"], prompt="{subject}"),
}

MOTIFS = {
    "none": dict(label="(none)", words=""),
    "acanthus": dict(label="Acanthus scrolls", words=", flowing acanthus leaf scrolls curling outward, deep-cut leaf lobes and veins"),
    "rose": dict(label="Roses", words=", open roses with layered petals, buds and leaves on curving stems"),
    "floral_crest": dict(label="Floral crest / crown ornament", words=", a symmetrical floral crest with a center flower and scrolling leaves to each side"),
    "animal": dict(label="Animal", words=", a lifelike animal carved in full relief with natural anatomy"),
    "western": dict(label="Western (longhorn, rope, star)", words=", western ranch style with a rope border, longhorn and Texas star accents"),
    "nautical": dict(label="Nautical (ship wheel, anchor, rope)", words=", nautical style with a ship's wheel, anchor, rope knots and waves"),
    "oak": dict(label="Oak leaves and acorns", words=", oak leaves and acorns on short branches"),
    "celtic": dict(label="Celtic knot / interlace", words=", an interlaced Celtic knot band with over-under strands"),
    "border": dict(label="Border / frame", words=", designed as a continuous decorative border"),
}

ROOMS = ["farmhouse kitchen", "cozy living room", "entry hall", "bedroom", "bathroom", "covered porch", "home office", "dining room"]

EDITS = {
    "to_relief": dict(
        label="Photo or sketch -> clay relief picture (for Hi3D / Cozy Create)",
        prompt="Turn this into a 3D clay render of a carved bas-relief of the same design, seen perfectly straight-on from the front: "
               "matte warm-gray clay, smooth sculpted surfaces, no texture, no wood grain, no color, soft even diffuse front light, "
               "plain flat light-gray background. Keep the design, its shapes and proportions exactly. {extra}"),
    "restyle": dict(
        label="Restyle (keep the layout)",
        prompt="Redraw this as {extra}. Keep the composition, layout and proportions the same."),
    "remove_bg": dict(
        label="Remove the background (plain white)",
        prompt="Remove the background completely and put the object on a plain pure white background with no shadow. "
               "Keep the object exactly as it is, every detail unchanged. {extra}"),
    "in_room": dict(
        label="Put my piece in a styled room",
        prompt="Place this exact wooden piece in a styled {room} as a professional catalog photograph, warm natural window light, "
               "soft realistic shadows. Keep the piece itself exactly as it is - shape, wood, carving and color unchanged. {extra}"),
    "free": dict(label="My own words", prompt="{extra}"),
}


def build(style="relief", subject="", motif="none", text="", room="cozy living room"):
    """the prompt for a style + motif + Joe's words"""
    if style not in STYLES:
        raise KeyError(f"no style {style!r}; have {sorted(STYLES)}")
    if motif not in MOTIFS:
        raise KeyError(f"no motif {motif!r}; have {sorted(MOTIFS)}")
    subject = (subject or "").strip()
    words = MOTIFS[motif]["words"]
    if not subject:
        if motif == "none" and style not in ("sign",):
            raise ValueError("say what to make (the subject), or pick a motif")
        subject = MOTIFS[motif]["label"].lower() if motif != "none" else "a decorative design"
        words = words if style != "free" else ""
    if style == "sign" and not text.strip():
        raise ValueError("a sign needs its words (text)")
    return STYLES[style]["prompt"].format(subject=subject, motif=words, text=text.strip(), room=room or ROOMS[1]).strip()


def build_edit(mode="to_relief", extra="", room="cozy living room"):
    if mode not in EDITS:
        raise KeyError(f"no edit {mode!r}; have {sorted(EDITS)}")
    if mode in ("restyle", "free") and not (extra or "").strip():
        raise ValueError("say how it should look")
    return " ".join(EDITS[mode]["prompt"].format(extra=(extra or "").strip(), room=room or ROOMS[1]).split())


def catalog():
    return dict(styles={k: dict(label=v["label"], aspect=v["aspect"], uses=v["uses"]) for k, v in STYLES.items()},
                motifs={k: v["label"] for k, v in MOTIFS.items()}, rooms=ROOMS,
                edits={k: v["label"] for k, v in EDITS.items()})
