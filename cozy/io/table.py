"""CSV and first-sheet XLSX reading without openpyxl."""

import csv
from pathlib import Path
import re
import zipfile
from xml.etree import ElementTree as ET


CELL_REFERENCE = re.compile(r"^([A-Za-z]+)[1-9][0-9]*$")


def _local_name(tag):
    return tag.rsplit("}", 1)[-1]


def _children(element, name):
    return [child for child in element if _local_name(child.tag) == name]


def _first(element, name):
    return next((child for child in element if _local_name(child.tag) == name), None)


def _string(element):
    """Concatenate ordinary and rich-text strings, excluding phonetic hints."""
    if element is None:
        return ""
    parts = []
    for child in element:
        name = _local_name(child.tag)
        if name == "t":
            parts.append(child.text or "")
        elif name == "r":
            parts.extend(
                item.text or "" for item in child if _local_name(item.tag) == "t"
            )
    return "".join(parts)


def _column(reference):
    match = CELL_REFERENCE.fullmatch(reference)
    if match is None:
        raise ValueError(f"invalid XLSX cell reference: {reference!r}")
    value = 0
    for letter in match.group(1).upper():
        value = value * 26 + ord(letter) - ord("A") + 1
    if value > 16384:
        raise ValueError("XLSX cell exceeds the maximum column XFD")
    return value - 1


def _cell_value(cell, shared_strings):
    cell_type = cell.get("t", "n")
    if cell_type == "inlineStr":
        return _string(_first(cell, "is"))

    value_element = _first(cell, "v")
    if value_element is None or value_element.text is None:
        return None
    value = value_element.text

    if cell_type == "s":
        try:
            index = int(value)
            if index < 0:
                raise ValueError
            return shared_strings[index]
        except (ValueError, IndexError) as exc:
            raise ValueError(f"invalid XLSX shared-string index: {value!r}") from exc
    if cell_type == "b":
        return value == "1"
    if cell_type in {"str", "e", "d"}:
        return value
    try:
        return float(value)
    except ValueError as exc:
        raise ValueError(f"invalid XLSX numeric value: {value!r}") from exc


def _read_xlsx(path):
    with zipfile.ZipFile(path) as archive:
        shared_strings = []
        if "xl/sharedStrings.xml" in archive.namelist():
            root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
            shared_strings = [
                _string(item) for item in root if _local_name(item.tag) == "si"
            ]
        try:
            root = ET.fromstring(archive.read("xl/worksheets/sheet1.xml"))
        except KeyError as exc:
            raise ValueError("XLSX has no xl/worksheets/sheet1.xml") from exc

    sheet_data = _first(root, "sheetData")
    if sheet_data is None:
        return []

    parsed_rows = []
    for row in _children(sheet_data, "row"):
        values = {}
        next_column = 0
        for cell in _children(row, "c"):
            reference = cell.get("r")
            column = _column(reference) if reference else next_column
            values[column] = _cell_value(cell, shared_strings)
            next_column = column + 1
        parsed_rows.append(values)

    if not parsed_rows or not parsed_rows[0]:
        return []

    header_values = parsed_rows[0]
    count = max(header_values) + 1
    headers = [
        "" if header_values.get(column) is None else str(header_values[column])
        for column in range(count)
    ]
    if len(set(headers)) != len(headers):
        raise ValueError("XLSX headers must be unique, including blank headers")

    return [
        {header: values.get(column) for column, header in enumerate(headers)}
        for values in parsed_rows[1:]
    ]


def read_table(path):
    """Read CSV strings or XLSX values; missing XLSX cells become None.

    XLSX formulas use cached values. Dates without explicit string typing
    remain numeric serial values because styles are not interpreted.
    """
    path = Path(path)
    extension = path.suffix.lower()
    if extension == ".csv":
        with path.open("r", encoding="utf-8-sig", newline="") as stream:
            return list(csv.DictReader(stream))
    if extension == ".xlsx":
        return _read_xlsx(path)
    raise ValueError(f"unsupported table format: {extension or '(no extension)'}")
