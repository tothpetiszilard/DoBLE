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


def find_label_file(part, directories, workshop=None):
    part = _label_key(part)
    keys = [part]
    keys.extend(_label_key(name) for name in LABEL_ALIASES.get(part, ()))
    family = CLUSTER_FAMILY_LABELS.get(part[:9])
    if family:
        keys.append(_label_key(family))

    files_by_key = {}
    all_files = []
    for directory in directories:
        if not directory.exists():
            continue
        for path in sorted(directory.iterdir()):
            if path.suffix.lower() != ".lbl" or not path.is_file():
                continue
            all_files.append(path)
            files_by_key.setdefault(_label_key(path.stem), path)

    if part in files_by_key:
        return files_by_key[part]

    redirect_target = _resolve_redirect(part, all_files, files_by_key, workshop)
    if redirect_target is not None:
        return redirect_target

    return next((files_by_key[key] for key in keys if key in files_by_key), None)


def _resolve_redirect(part, all_files, files_by_key, workshop=None):
    if len(part) < 2:
        return None
    prefix = part[:2]
    candidates = []
    if workshop is not None:
        candidates.append(_label_key(f"{prefix}-{workshop:02X}"))
        candidates.append(_label_key(f"{prefix}-{workshop:02d}"))
    for path in all_files:
        stem = _label_key(path.stem)
        if candidates and stem not in candidates:
            continue
        if not candidates and not (len(stem) == 4 and stem.startswith(prefix)):
            continue
        try:
            text = _read_label_text(path)
        except OSError:
            continue
        for row in csv.reader(text.splitlines(), skipinitialspace=True):
            if len(row) < 3 or row[0].strip().upper() != "REDIRECT":
                continue
            target_stem = _label_key(row[1].strip().removesuffix(".lbl").removesuffix(".LBL"))
            for raw_pattern in row[2:]:
                pattern = _label_key(raw_pattern.split(";")[0])
                if pattern and _wildcard_match(part, pattern) and target_stem in files_by_key:
                    return files_by_key[target_stem]
    return None


def _wildcard_match(part, pattern):
    regex = "^" + "".join("." if ch == "?" else re.escape(ch) for ch in pattern) + "$"
    return re.match(regex, part) is not None


def _label_key(text):
    return re.sub(r"[-\s]", "", text).upper()


def _read_label_text(path):
    try:
        return path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        return path.read_text(encoding="cp1252")


def _clean_note(text):
    return text.replace("\\n", "\n").strip()


@dataclass
class BlockLabel:
    title: str = ""
    fields: dict[int, tuple[str, str]] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


@dataclass
class AdaptationLabel:
    title: str = ""
    fields: dict[int, tuple[str, str]] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class CodingSection:
    mask: str
    name: str
    choices: tuple[tuple[int, str], ...] = ()
    flags: tuple[tuple[int, str], ...] = ()


@dataclass
class LabelProfile:
    blocks: dict[int, BlockLabel] = field(default_factory=dict)
    basic_settings: dict[int, BlockLabel] = field(default_factory=dict)
    adaptations: dict[int, AdaptationLabel] = field(default_factory=dict)
    coding: list[str] = field(default_factory=list)
    long_coding: list[str] = field(default_factory=list)
    security: list[str] = field(default_factory=list)
    login: list[str] = field(default_factory=list)
    output_tests: dict[int, str] = field(default_factory=dict)

    def has_any(self):
        return bool(
            any(block.fields or block.title for block in self.blocks.values())
            or any(block.fields or block.title for block in self.basic_settings.values())
            or self.adaptations
            or self.coding
            or self.long_coding
            or self.security
            or self.login
            or self.output_tests
        )


def _store_block_row(target, number, slot, row):
    if slot == "0":
        title = " ".join(part.strip() for part in row[2:] if part.strip())
        if title:
            target.setdefault(number, BlockLabel()).title = title
    elif slot in ("1", "2", "3", "4"):
        name = " ".join(part.strip() for part in row[2:4] if part.strip())
        notes = ", ".join(part.strip() for part in row[4:] if part.strip())
        if name:
            target.setdefault(number, BlockLabel()).fields[int(slot)] = (name, notes)
    elif slot.isdecimal() and int(slot) >= 5:
        line = ",".join(row[2:]).strip()
        target.setdefault(number, BlockLabel()).notes.append(line)


def load_label_profile(path):
    text = _read_label_text(path)
    profile = LabelProfile()

    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith(";"):
            continue
        row = next(csv.reader([raw_line], skipinitialspace=True), [])
        if not row:
            continue
        head = row[0].strip()

        if len(row) >= 2 and re.fullmatch(r"C[0-9]{1,3}", head, re.IGNORECASE):
            entry = ",".join(row[1:]).strip()
            if entry:
                profile.coding.append(entry)
            continue

        if len(row) >= 4 and head.upper() == "LC":
            profile.long_coding.append(",".join(part.strip() for part in row[1:]))
            continue

        if len(row) >= 2 and re.fullmatch(r"S[0-9]{1,3}", head, re.IGNORECASE):
            entry = ",".join(row[1:]).strip()
            if entry:
                profile.security.append(entry)
            continue

        if len(row) >= 2 and re.fullmatch(r"L[0-9]{1,3}", head, re.IGNORECASE):
            entry = ",".join(row[1:]).strip()
            if entry:
                profile.login.append(entry)
            continue

        output_match = re.fullmatch(r"T([0-9]{1,5})", head, re.IGNORECASE)
        if len(row) >= 2 and output_match:
            code = int(output_match.group(1))
            description = ",".join(row[1:]).strip()
            if 0 <= code <= 0xFFFF and description:
                profile.output_tests[code] = description
            continue

        basic_match = re.fullmatch(r"B([0-9]{1,3})", head, re.IGNORECASE)
        if len(row) >= 3 and basic_match:
            number = int(basic_match.group(1))
            slot = row[1].strip()
            if number <= 255 and slot.isdecimal():
                _store_block_row(profile.basic_settings, number, slot, row)
            continue

        adapt_match = re.fullmatch(r"A([0-9]{1,3})", head, re.IGNORECASE)
        if len(row) >= 3 and adapt_match:
            channel = int(adapt_match.group(1))
            slot = row[1].strip()
            if channel <= 255 and slot.isdecimal():
                slot_num = int(slot)
                item = profile.adaptations.setdefault(channel, AdaptationLabel())
                if slot_num == 0:
                    title = " ".join(part.strip() for part in row[2:] if part.strip())
                    if title:
                        item.title = title
                elif 1 <= slot_num <= 4:
                    name = " ".join(part.strip() for part in row[2:4] if part.strip())
                    notes = ", ".join(part.strip() for part in row[4:] if part.strip())
                    if name:
                        item.fields[slot_num] = (name, notes)
                elif slot_num == 5:
                    heading = ",".join(row[2:]).strip()
                    if heading and not item.title:
                        item.title = heading
                else:
                    item.notes.append(_clean_note(",".join(row[2:])))
            continue

        if len(row) >= 3 and re.fullmatch(r"[0-9]{1,3}", head):
            number = int(head)
            slot = row[1].strip()
            if number <= 255 and slot in ("0", "1", "2", "3", "4"):
                _store_block_row(profile.blocks, number, slot, row)

    if not profile.has_any():
        raise ValueError("No diagnostic labels found. Select a .lbl file, not a redirect list.")
    return profile


def load_labels(path):
    profile = load_label_profile(path)
    if (not profile.coding and not profile.security
            and not any(block.fields for block in profile.blocks.values())):
        raise ValueError("No measuring-block or short-coding labels found. Select a .lbl file, not a redirect list.")
    return profile.blocks, profile.coding, profile.security


def parse_coding_sections(lines):
    sections = []
    mask = name = ""
    options = []
    for line in [*lines, ""]:
        header = re.fullmatch(r"([x?]*\?[x?]*)\s*:\s*(.+)", line, re.IGNORECASE)
        if header or not line:
            if mask:
                choices = tuple((number, text) for add, number, text in options if not add)
                flags = tuple((number, text) for add, number, text in options if add and number)
                sections.append(CodingSection(mask.lower(), name, choices, flags))
            mask = name = ""
            if header:
                mask, name = header.groups()
                options = []
        elif mask:
            for entry in re.split(r"\s+/\s+(?=\+?[0-9]+\s*[=-])", line):
                option = re.fullmatch(r"(\+?)([0-9]+)\s*[=-]\s*(.+)", entry)
                if option:
                    add, value, description = option.groups()
                    options.append((bool(add), int(value), description))
    return sections


def extract_coding_digits(coding, mask):
    if len(mask) > len(coding):
        return ""
    tail = coding[-len(mask):]
    return "".join(digit for digit, marker in zip(tail, mask.lower()) if marker == "?")


def replace_coding_digits(coding, mask, value):
    coding = coding.zfill(max(7, len(coding)))
    if len(mask) > len(coding):
        raise ValueError("Coding mask exceeds coding length")
    width = mask.lower().count("?")
    formatted = f"{value:0{width}d}"
    if value < 0 or len(formatted) > width:
        raise ValueError(f"Value {value} does not fit {width}-digit coding field")
    prefix = coding[:-len(mask)]
    tail = list(coding[-len(mask):])
    cursor = 0
    for index, marker in enumerate(mask.lower()):
        if marker == "?":
            tail[index] = formatted[cursor]
            cursor += 1
    return prefix + "".join(tail)


def decode_coding(coding, lines):
    results = []
    for section in parse_coding_sections(lines):
        digits = extract_coding_digits(coding, section.mask)
        if digits:
            options = [
                *((False, number, text) for number, text in section.choices),
                *((True, number, text) for number, text in section.flags),
            ]
            results.append(f"{section.name}: {digits} - {_coding_options(int(digits), options)}")
    return results


def decode_long_coding(coding_hex, lines):
    raw = bytes.fromhex(coding_hex)
    results = []
    for line in lines:
        parts = [part.strip() for part in line.split(",")]
        if len(parts) < 3 or not parts[0].isdecimal():
            continue
        byte_index = int(parts[0])
        if byte_index >= len(raw):
            continue
        spec = parts[1]
        value = raw[byte_index]
        if spec.endswith("="):
            continue
        if "~" in spec and len(parts) >= 4:
            lo_str, _, hi_str = spec.partition("~")
            if lo_str.isdecimal() and hi_str.isdecimal():
                lo, hi = int(lo_str), int(hi_str)
                if not 0 <= lo <= hi <= 7:
                    continue
                mask = ((1 << (hi - lo + 1)) - 1) << lo
                try:
                    expected = int(parts[2], 16)
                except ValueError:
                    continue
                if (value & mask) == expected:
                    results.append(f"Byte {byte_index:02d} bits {lo}-{hi} (0x{expected:02X}): {','.join(parts[3:])}")
        elif spec.isdecimal():
            bit = int(spec)
            if 0 <= bit <= 7 and (value & (1 << bit)):
                results.append(f"Byte {byte_index:02d} bit {bit}: {','.join(parts[2:])}")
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
