"""Data add-ins, the Fusion capabilities (ParameterIO: parameters to / from CSV; ExportCutlist: a cut list grouped by size + material as
CSV / JSON / HTML) - our own code, no code taken.

  params_export   a design's parameter sheet -> CSV (name, value, unit, note)
  params_import   a CSV back in: every changed row goes through set_parameter (each one PROVES it moved the model - an orphan is
                  refused and reported, the rest still apply)
  cutlist_export  a design's cut list (or a box made by box_make) grouped by T x W x L + species: qty, board feet, the parts in it"""
import csv
import html
import json
import os

from ..units import frac


def params_export(cozy, doc, path):
    sheet = cozy.parameters(doc)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["name", "value", "unit", "note"])
        for k in sorted(sheet):
            w.writerow([k, sheet[k]["value"], "in", sheet[k].get("note", "")])
    return dict(path=path, parameters=len(sheet))


def params_import(cozy, doc, path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    if not rows or "name" not in rows[0] or "value" not in rows[0]:
        raise ValueError(f"{path}: needs a header row with name, value (unit, note optional)")
    sheet = cozy.parameters(doc)
    done, same, refused = [], [], []
    for r in rows:
        n, v = r["name"].strip(), r["value"].strip()
        if n not in sheet:
            refused.append(dict(name=n, reason="no such parameter"))
            continue
        try:
            if float(sheet[n]["value"]) == float(v):
                same.append(n)
                continue
        except ValueError:
            pass
        try:
            out = cozy.set_parameter(doc, n, v)
            done.append(dict(name=n, value=v, moved=len(out.get("moved", []))))
        except Exception as e:
            refused.append(dict(name=n, value=v, reason=str(e)[:200]))
    return dict(changed=done, unchanged=same, refused=refused)


def _bf(T, W, L, qty):
    return round(float(T) * float(W) * float(L) * int(qty) / 144.0, 3)


def group(rows):
    """cut-list rows ({part, qty, T, W, L, species}) grouped by size + species"""
    g = {}
    for r in rows:
        key = (round(float(r["T"]), 4), round(float(r["W"]), 4), round(float(r["L"]), 4), r.get("species", "pine"))
        e = g.setdefault(key, dict(T=key[0], W=key[1], L=key[2], species=key[3], qty=0, parts=[]))
        e["qty"] += int(r.get("qty", 1))
        e["parts"].append(r.get("part") or r.get("name"))
    out = sorted(g.values(), key=lambda e: (e["species"], -e["T"], -e["L"], -e["W"]))
    for e in out:
        e["board_feet"] = _bf(e["T"], e["W"], e["L"], e["qty"])
        e["size"] = f"{frac(e['T'])} x {frac(e['W'])} x {frac(e['L'])}"
    return out


def cutlist_export(rows, path, fmt=None, title="Cut list"):
    fmt = (fmt or os.path.splitext(path)[1].lstrip(".") or "csv").lower()
    G = group(rows)
    total = round(sum(e["board_feet"] for e in G), 3)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    if fmt == "csv":
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["qty", "T", "W", "L", "size", "species", "board_feet", "parts"])
            for e in G:
                w.writerow([e["qty"], e["T"], e["W"], e["L"], e["size"], e["species"], e["board_feet"], "; ".join(map(str, e["parts"]))])
            w.writerow([])
            w.writerow(["", "", "", "", "", "total", total, ""])
    elif fmt == "json":
        with open(path, "w", encoding="utf-8") as f:
            json.dump(dict(title=title, groups=G, board_feet=total), f, indent=1)
    elif fmt == "html":
        rows_h = "".join(f"<tr><td>{e['qty']}</td><td>{html.escape(e['size'])}</td><td>{html.escape(e['species'])}</td>"
                         f"<td>{e['board_feet']}</td><td>{html.escape(', '.join(map(str, e['parts'])))}</td></tr>" for e in G)
        page = (f"<!doctype html><meta charset=utf-8><title>{html.escape(title)}</title>"
                "<style>body{font:11pt sans-serif;background:#fff;color:#000}table{border-collapse:collapse}td,th{border:1px solid #444;"
                "padding:4px 8px;text-align:left}</style>"
                f"<h1>{html.escape(title)}</h1><table><tr><th>Qty</th><th>T x W x L (in)</th><th>Species</th><th>Board feet</th><th>Parts</th></tr>"
                f"{rows_h}<tr><th colspan=3>Total</th><th>{total}</th><th></th></tr></table>")
        with open(path, "w", encoding="utf-8") as f:
            f.write(page)
    else:
        raise ValueError("fmt: csv, json or html")
    return dict(path=path, groups=len(G), board_feet=total, fmt=fmt)
