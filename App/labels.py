import csv
import re
from dataclasses import dataclass, field


@dataclass
class BlockLabel:
    title: str = ""
    fields: dict[int, tuple[str, str]] = field(default_factory=dict)


def load_labels(path):
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        text = path.read_text(encoding="cp1252")

    labels = {}
    for row in csv.reader(text.splitlines(), skipinitialspace=True):
        if len(row) < 3 or not re.fullmatch(r"[0-9]{1,3}", row[0].strip()):
            continue
        number = int(row[0])
        slot = row[1].strip()
        if number > 255 or slot not in ("0", "1", "2", "3", "4"):
            continue
        if slot == "0":
            title = " ".join(part.strip() for part in row[2:] if part.strip())
            if title:
                labels.setdefault(number, BlockLabel()).title = title
        else:
            name = " ".join(part.strip() for part in row[2:4] if part.strip())
            notes = ", ".join(part.strip() for part in row[4:] if part.strip())
            if name:
                labels.setdefault(number, BlockLabel()).fields[int(slot)] = (name, notes)
    if not any(block.fields for block in labels.values()):
        raise ValueError("No measuring-block field labels found. Select a measuring-block .lbl file, not a redirect list.")
    return labels
