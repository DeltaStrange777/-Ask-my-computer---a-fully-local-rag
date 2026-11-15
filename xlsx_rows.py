"""
Row-wise chunking for Excel files.

Docling exports a spreadsheet as big markdown tables, so one chunk mixes dozens of rows and the
embedding can no longer tell "Egypt" from "Kuwait". Here every spreadsheet row becomes its own
chunk, and every value carries its column header, e.g.

    Sheet Data: Kuwait | Country Code: KWT | Indicator Name: Population growth (annual %) |
    Indicator Code: SP.POP.GROW | Values by year: 1960: 8.2, ..., 2015: 4.4991, ...

Returns [(sheet_number, chunk_text), ...]; sheet_number is 1-based and is shown as "sheet N"
in the citations.
"""
import datetime
import re

import openpyxl

MAX_CHARS = 3000   # a row longer than this is split, repeating the row title in each piece
PIECE_CHARS = 2500
YEAR = re.compile(r"(18|19|20)\d\d")


def _fmt(v):
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, float):
        return str(int(v)) if v == int(v) else f"{v:.5f}"
    if isinstance(v, (datetime.datetime, datetime.date)):
        return v.date().isoformat() if isinstance(v, datetime.datetime) else v.isoformat()
    return re.sub(r"\s+", " ", str(v)).strip()


def _header_index(rows):
    """The header row = the row with the most filled cells among the first 10 (first one wins ties)."""
    best, best_n = None, 1
    for i, r in enumerate(rows[:10]):
        n = sum(1 for c in r if c not in (None, ""))
        if n > best_n:
            best, best_n = i, n
    return best


def _split(title, parts):
    """Greedy split of 'label: value' parts into pieces under PIECE_CHARS, each led by the title."""
    pieces, cur = [], []
    size = len(title)
    for p in parts:
        if cur and size + len(p) > PIECE_CHARS:
            pieces.append(cur)
            cur, size = [], len(title)
        cur.append(p)
        size += len(p) + 3
    if cur:
        pieces.append(cur)
    return pieces


def xlsx_row_chunks(file_path):
    wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
    out = []
    for sheet_no, name in enumerate(wb.sheetnames, start=1):
        rows = list(wb[name].iter_rows(values_only=True))
        h = _header_index(rows)
        if h is None:
            continue
        headers = [_fmt(c) if c not in (None, "") else "" for c in rows[h]]
        name_col = next((j for j, x in enumerate(headers) if "name" in x.lower()), None)

        for r in rows[h + 1:]:
            cells = [(headers[j] if j < len(headers) else "", _fmt(v))
                     for j, v in enumerate(r) if v not in (None, "")]
            if len(cells) < 2:
                continue
            title = None
            fields, years = [], []
            for j, v in enumerate(r):
                if v in (None, ""):
                    continue
                label = headers[j] if j < len(headers) else ""
                val = _fmt(v)
                if j == name_col:
                    title = val
                elif YEAR.fullmatch(label):
                    years.append(f"{label}: {val}")
                else:
                    fields.append(f"{label}: {val}" if label else val)
            if title is None:
                title = cells[0][1]
            parts = fields + ([f"Values by year: {', '.join(years)}"] if years else [])
            lead = f"Sheet {name}: {title}"
            text = lead + " | " + " | ".join(parts) if parts else lead
            if len(text) <= MAX_CHARS:
                out.append((sheet_no, text))
            else:
                for piece in _split(lead, parts):
                    out.append((sheet_no, f"{lead} (continued) | " + " | ".join(piece)))
    wb.close()
    return out