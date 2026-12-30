import csv
import re
from dataclasses import dataclass, field


LABEL_ALIASES = {
    "1K0907530P": ("1K0-907-530-V3",),
    "03G906021JH": ("03G-906-021-BMM", "03G-906-021-BMM-8P-Dash"),
    "8P0920931E": ("8P0-920-xxx-17-MY8",),
}
# The 8P-17 redirect table distinguishes variants of 931 by suffix.
CLUSTER_FAMILY_LABELS = {
    "8P0920930": "8P0-920-xxx-17-MY7",
    "8P0920932": "8P0-920-xxx-17-MY8",
}


def find_label_file(part, directories):
    part = _label_key(part)
    keys = [part]
    keys.extend(_label_key(name) for name in LABEL_ALIASES.get(part, ()))
    family = CLUSTER_FAMILY_LABELS.get(part[:9])
    if family:
        keys.append(_label_key(family))

    matches = {}
    for directory in directories:
        if not directory.exists():
            continue
        for path in sorted(directory.iterdir()):
            if path.suffix.lower() != ".lbl":
                continue
            key = _label_key(path.stem)
            if key in keys and path.is_file():
                matches.setdefault(key, path)
    return next((matches[key] for key in keys if key in matches), None)


def _label_key(text):
    return re.sub(r"[-\s]", "", text).upper()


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
    coding = []
    security = []
    for row in csv.reader(text.splitlines(), skipinitialspace=True):
        if len(row) >= 2 and re.fullmatch(r"C[0-9]{2}", row[0].strip(), re.IGNORECASE):
            coding.append(",".join(row[1:]).strip())
            continue
        if len(row) >= 2 and re.fullmatch(r"S[0-9]{2}", row[0].strip(), re.IGNORECASE):
            entry = ",".join(row[1:]).strip()
            if entry:
                security.append(entry)
            continue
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
    if not coding and not security and not any(block.fields for block in labels.values()):
        raise ValueError("No measuring-block or short-coding labels found. Select a .lbl file, not a redirect list.")
    return labels, coding, security


def decode_coding(coding, lines):
    results = []
    mask = ""
    options = []
    for line in [*lines, ""]:
        header = re.fullmatch(r"([x?]*\?[x?]*)\s*:\s*(.+)", line, re.IGNORECASE)
        if header or not line:
            if mask:
                # Short masks describe the rightmost digits of the padded coding.
                digits = "".join(digit for digit, marker in zip(coding[-len(mask):], mask)
                                 if marker == "?") if len(mask) <= len(coding) else ""
                if digits:
                    value = int(digits)
                    results.append(f"{name}: {digits} - {_coding_options(value, options)}")
            mask = ""
            if header:
                mask, name = header.groups()
                options = []
        elif mask:
            for entry in re.split(r"\s+/\s+(?=\+?[0-9]+\s*[=-])", line):
                option = re.fullmatch(r"(\+?)([0-9]+)\s*[=-]\s*(.+)", entry)
                if option:
                    add, value, description = option.groups()
                    options.append((bool(add), int(value), description))
    return results


def _coding_options(value, options):
    choices = {number: text for add, number, text in options if not add}
    flags = {number: text for add, number, text in options if add and number}
    if value in choices:
        return choices[value]
    if choices and len(flags) == 1:
        offset, text = next(iter(flags.items()))
        if value - offset in choices:
            return f"{choices[value - offset]}; {text}"
    if not choices and flags and all(bit & (bit - 1) == 0 for bit in flags):
        enabled = []
        for bit, text in flags.items():
            if value & bit:
                enabled.append(text)
                value &= ~bit
        if value:
            enabled.append(f"Unrecognized remainder: +{value}")
        return "; ".join(enabled) or "No listed options set"
    return "Not defined in this LBL"
