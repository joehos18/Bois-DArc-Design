"""The free library on paper: a CONTACT SHEET (each item's picture, title, source, licence, OK to sell / credit) and the LICENCE TABLE
(every item: source, URL, licence, author, credit, OK to sell, why) as Markdown + CSV, with the sources' own terms on top."""
from .. import rundate as _RD  # DATE-1b: the one date source (COZY_JOB_DATE, else the run's date, else today)
import csv
import os
import time

from . import licences as L, store

BG, INK, DIM, OK, CREDIT, NO = (24, 22, 20), (236, 230, 220), (160, 150, 138), (110, 190, 110), (230, 190, 90), (220, 100, 90)


def _font(n):
    from PIL import ImageFont
    for f in ("segoeui.ttf", "arial.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(f, n)
        except Exception:
            continue
    return ImageFont.load_default()


def contact_sheet(recs, out, title, cols=8, cell=220):
    """pictures in a grid, 10 pt+ labels (Joe's print rule), pages of cols x 6 -> the list of PNG pages"""
    from PIL import Image, ImageDraw
    pages, per = [], cols * 6
    f1, f2, fh = _font(15), _font(13), _font(28)
    for p0 in range(0, max(len(recs), 1), per):
        chunk = recs[p0:p0 + per]
        rows = max(1, (len(chunk) + cols - 1) // cols)
        W, H = cols * cell + 20, 70 + rows * (cell + 62) + 10
        im = Image.new("RGB", (W, H), BG)
        d = ImageDraw.Draw(im)
        d.text((14, 16), f"{title}  -  {p0 + 1}-{p0 + len(chunk)} of {len(recs)}  ({_RD.job_date()})", fill=INK, font=fh)
        for i, r in enumerate(chunk):
            x, y = 10 + (i % cols) * cell, 70 + (i // cols) * (cell + 62)
            pic = r.get("picture") or r.get("thumb")
            try:
                t = Image.open(pic).convert("RGB")
                t.thumbnail((cell - 12, cell - 12))
                im.paste(t, (x + (cell - t.width) // 2, y + (cell - 12 - t.height) // 2))
            except Exception:
                d.rectangle([x + 6, y + 6, x + cell - 6, y + cell - 18], outline=DIM)
            col = OK if r.get("ok_to_sell") and not r.get("needs_credit") else (CREDIT if r.get("ok_to_sell") else NO)
            tag = "OK to sell" if col == OK else ("OK + credit" if col == CREDIT else "NOT to sell")
            d.text((x + 4, y + cell - 10), str(r.get("title", ""))[:28], fill=INK, font=f1)
            d.text((x + 4, y + cell + 8), f"{L.SOURCES.get(r['source'], {}).get('name', r['source'])[:18]} - {str(r.get('licence'))[:14]}",
                   fill=DIM, font=f2)
            d.text((x + 4, y + cell + 26), tag + (f"  ({r.get('theme')})" if r.get("theme") else ""), fill=col, font=f2)
        path = out if len(recs) <= per else out.replace(".png", f" {p0 // per + 1}.png")
        im.save(path)
        pages.append(path)
    return pages


def write(out, kind="", query="", ok_only=False, title="Bois D'Arc Design Free Library", root=None):
    os.makedirs(out, exist_ok=True)
    recs = store.search(query, kind, "", ok_only, 100000, root)
    order = {"vector": 0, "relief": 1, "texture": 2, "terrain": 3}
    recs.sort(key=lambda r: (order.get(r["kind"], 9), r.get("theme") or "", r["title"].lower()))
    sheets = []
    for k in ("vector", "relief", "texture", "terrain"):
        kr = [r for r in recs if r["kind"] == k]
        if kr:
            sheets += contact_sheet(kr, os.path.join(out, f"Free Library {k}s - contact sheet.png"), f"{title} - {k}s")
    md = [f"# {title} - licence table ({_RD.job_date()})", "",
          "Joe sells what he carves: **CC0 / public domain = OK to sell**, **CC-BY = OK to sell WITH the credit** (Bois D'Arc Design prints it "
          "on the job's READ FIRST), BY-SA = not called OK, NC / ND = never downloaded. A logo, seal or insignia is never called OK "
          "even when the drawing is free (trademark / law).", "", "## The sources (their own terms, read 10-20-2026)", "",
          "| Source | Gives | Licence | Status | Terms page | What it says |", "|---|---|---|---|---|---|"]
    for k, s in L.SOURCES.items():
        md.append(f"| {s['name']} | {s['kind']} | {s['licence']} | {s['status']} | {s['licence_url']} | \"{s.get('quote') or ''}\" - {s['terms']} |")
    md += ["", f"## The items ({len(recs)})", "", "| # | Kind | Title | Source | Licence | OK to sell | Author | Credit / why | Page |",
           "|---|---|---|---|---|---|---|---|---|"]
    for i, r in enumerate(recs, 1):
        ok = "yes" if r.get("ok_to_sell") and not r.get("needs_credit") else ("yes + CREDIT" if r.get("ok_to_sell") else "NO")
        why = r["attribution"] if r.get("needs_credit") else r.get("ok_why", "")
        md.append(f"| {i} | {r['kind']} | {r['title']} | {L.SOURCES.get(r['source'], {}).get('name', r['source'])} | {r.get('licence')} | {ok} | "
                  f"{(r.get('author') or '').replace('|', '/')[:60]} | {why.replace('|', '/')} | {r.get('url') or ''} |")
    with open(os.path.join(out, "Free Library licence table.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    with open(os.path.join(out, "Free Library licence table.csv"), "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["id", "kind", "theme", "title", "source", "licence", "ok_to_sell", "needs_credit", "author", "attribution", "why", "url",
                    "folder", "checked"])
        for r in recs:
            w.writerow([r["id"], r["kind"], r.get("theme") or "", r["title"], r["source"], r.get("licence"), r.get("ok_to_sell"),
                        r.get("needs_credit"), r.get("author") or "", r.get("attribution"), r.get("ok_why"), r.get("url") or "",
                        r.get("folder"), r.get("checked")])
    counts = {}
    for r in recs:
        c = counts.setdefault(r["kind"], dict(items=0, ok_to_sell=0, credit=0, not_ok=0))
        c["items"] += 1
        c["ok_to_sell" if r.get("ok_to_sell") and not r.get("needs_credit") else ("credit" if r.get("ok_to_sell") else "not_ok")] += 1
    return dict(folder=out, sheets=sheets, table=os.path.join(out, "Free Library licence table.md"),
                csv=os.path.join(out, "Free Library licence table.csv"), counts=counts, items=len(recs))
