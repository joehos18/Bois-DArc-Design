"""Import CNC Tool Catalog R2 (Tool Inventory R2.csv) into the Cozy tool library - lengths in inches.
Drafted by the Area51 coder (qwen3.6:35b-coding, 10-17-2026), reviewed + fixed by Rowan: a mm RANGE keeps its unit on both
numbers; a taper angle must carry a degree word; qty that is not a number counts as 1."""
import csv
import json
import re
import os
import argparse
from fractions import Fraction

def parse_length(text):
    if not text or not text.strip():
        return None
    text = text.strip()
    approx = False
    if text.startswith("~") or text.lower().startswith("approx"):
        approx = True
        text = text.lstrip("~").strip()
    if text.startswith("R"):
        text = text[1:]
    if text.endswith("°") or text.endswith("deg") or text.endswith("degree"):
        return None
    is_range = False
    # Check for range: "a-b" where a and b are numbers (with optional fractions) but NOT "1-1/4" style
    # A range has a decimal or whole number on both sides.
    # "1-1/4" is 1.25. "0.8-3.175" is a range.
    # Regex for range: number dash number, where neither side is just an integer followed by a slash (fraction part)
    # Actually, simpler: if it contains a dash, check if it looks like a range.
    # Range pattern: \d+(\.\d+)?-\d+(\.\d+)? (no fractions on sides)
    # Fraction pattern: \d+-?\d*/\d+
    
    # Let's parse the string into parts.
    # If it contains a dash, we need to be careful.
    if '-' in text:
        # Split by dash, but keep the dash if it's part of a fraction like 1-1/4
        # We can try to parse the whole thing as a single value first.
        try:
            val = _parse_single_length(text)
            if val is not None:
                return {"in": val, "approx": approx, "raw": text}
        except:
            pass
        
        # If that failed, it might be a range.
        # Split by dash that is not inside a fraction.
        # Simple heuristic: split by '-' if the parts look like numbers.
        parts = text.split('-')
        if len(parts) == 2:
            p1 = parts[0].strip()
            p2 = parts[1].strip()
            m_unit = re.search(r"(mm|in|\")\s*$", p2)
            if m_unit and not re.search(r"(mm|in|\")\s*$", p1):
                p1 = p1 + " " + m_unit.group(1)
            # Check if p1 and p2 are valid lengths (numbers or fractions)
            try:
                v1 = _parse_single_length(p1)
                v2 = _parse_single_length(p2)
                if v1 is not None and v2 is not None:
                    # It is a range
                    return {"in": max(v1, v2), "min_in": min(v1, v2), "approx": False, "range": True, "raw": text}
            except:
                pass
    else:
        try:
            val = _parse_single_length(text)
        except (ValueError, ZeroDivisionError):
            val = None
        if val is not None:
            return {"in": val, "approx": approx, "raw": text}
    return None

def _parse_single_length(text):
    if not text:
        return None
    # Remove unit suffix
    unit = "in"
    if text.lower().endswith("mm"):
        unit = "mm"
        text = text[:-2].strip()
    elif text.lower().endswith("in"):
        unit = "in"
        text = text[:-2].strip()
    elif text.endswith('"'):
        unit = "in"
        text = text[:-1].strip()
    
    # Parse fraction or decimal
    if '/' in text:
        # Handle mixed fractions like 1-1/4
        if '-' in text:
            parts = text.split('-')
            whole = int(parts[0])
            frac = Fraction(parts[1])
            val = whole + frac
        else:
            val = Fraction(text)
    else:
        val = float(text)
    
    if unit == "mm":
        val = val / 25.4
    return round(float(val), 5)

def parse_angle(text):
    if not text or not text.strip():
        return None
    text = text.strip()
    # Remove non-degree suffixes like "V", "deg", "degree", "°"
    # Look for a number followed by optional space and degree indicator
    match = re.search(r'(\d+(?:\.\d+)?)\s*(?:deg|degree|°)', text, re.I)
    if match:
        return float(match.group(1))
    return None

def tool_from_row(row):
    shop_id = row.get('id', '').strip()
    brand = row.get('brand', '').strip()
    model = row.get('model', '').strip()
    type_ = row.get('type', '').strip()
    try:
        qty = int(row.get('qty', '').strip() or 1)
    except ValueError:
        qty = 1
    cnc_use = row.get('cnc_use', '').strip()
    cnc_ok = cnc_use == "CNC yes"
    
    # Parse lengths
    dia_raw = row.get('dia', '').strip()
    shank_raw = row.get('shank', '').strip()
    cut_raw = row.get('cut_length', '').strip()
    oal_raw = row.get('oal', '').strip()
    
    dia_in = None
    shank_in = None
    flute_in = None
    oal_in = None
    approx = False
    
    d = parse_length(dia_raw)
    if d:
        dia_in = d['in']
        if d.get('approx') or d.get('range'):
            approx = True
            
    s = parse_length(shank_raw)
    if s:
        shank_in = s['in']
        if s.get('approx') or s.get('range'):
            approx = True
            
    f = parse_length(cut_raw)
    if f:
        flute_in = f['in']
        if f.get('approx') or f.get('range'):
            approx = True
            
    o = parse_length(oal_raw)
    if o:
        oal_in = o['in']
        if o.get('approx') or o.get('range'):
            approx = True
            
    # Radius and Taper
    radius_raw = row.get('radius_angle', '').strip()
    ball_radius_in = None
    taper_deg = None
    
    if radius_raw:
        if radius_raw.startswith('R'):
            r_val = parse_length(radius_raw)
            if r_val:
                ball_radius_in = r_val['in']
        else:
            ang = parse_angle(radius_raw)
            if ang is not None:
                taper_deg = ang
                
    # Check notes for taper
    notes_raw = row.get('notes', '').strip()
    if taper_deg is None and notes_raw:
        ang = parse_angle(notes_raw)
        if ang is not None:
            # Check if it looks like a taper description
            if 'taper' in notes_raw.lower():
                taper_deg = ang
                
    # Photos
    photos_raw = row.get('photos', '').strip()
    photos = []
    if photos_raw and photos_raw.lower() != 'none':
        photos = [p.strip() for p in photos_raw.split(';') if p.strip()]
        
    notes = notes_raw
    
    return {
        "shop_id": shop_id,
        "brand": brand,
        "model": model,
        "type": type_,
        "qty": qty,
        "dia_in": dia_in,
        "shank_in": shank_in,
        "flute_in": flute_in,
        "oal_in": oal_in,
        "ball_radius_in": ball_radius_in,
        "taper_deg": taper_deg,
        "cnc_use": cnc_use,
        "cnc_ok": cnc_ok,
        "photos": photos,
        "notes": notes,
        "approx": approx,
        "source": "Tool Inventory R2.csv"
    }

def import_catalog(csv_path):
    tools = []
    with open(csv_path, 'r', encoding='utf-8-sig', newline='') as f:
        reader = csv.DictReader(f)
        for row in reader:
            tools.append(tool_from_row(row))
    return tools

def main():
    parser = argparse.ArgumentParser(description="Import CNC tool inventory")
    parser.add_argument("csv_path", help="Path to CSV file")
    parser.add_argument("out_json", help="Path to output JSON file")
    args = parser.parse_args()
    
    tools = import_catalog(args.csv_path)
    
    output = {
        "version": 1,
        "source": args.csv_path,
        "tools": tools
    }
    
    with open(args.out_json, 'w', encoding='utf-8') as f:
        json.dump(output, f, indent=1)
        
    count = len(tools)
    with_dia = sum(1 for t in tools if t['dia_in'] is not None)
    print(f"Imported {count} tools, {with_dia} have diameter.")

if __name__ == "__main__":
    main()
