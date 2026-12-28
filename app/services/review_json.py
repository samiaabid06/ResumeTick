"""Reads the JSON an AI model wrote for a resume review, also when it was cut off or has mistakes in it.

Free models get JSON wrong quite often. In one real answer, six of ten notes had a full stop where a comma belongs:

  "rewrite": "Cleaned [number] rows of data.". "plain": "Cleaned data ..."

So when the JSON is not valid, the answer is read field by field, and each field ends where the next one starts.
A text that still looks garbled is left out. It is never shown.
"""

import json
import logging
import re

log = logging.getLogger("resumetick.ai")

NAMES = "overview|steps|notes|line|good|note|missing|add|rewrite|plain"
VALUE = r'(?=["\[\d]|true\b|false\b|null\b)'  # how a value starts
FIELD = re.compile(  # "name":  or, before a value, "name" without its colon, or a name with only one of its quotes
    rf'"({NAMES})"\s*:\s*|"({NAMES})"[\s.,;]*{VALUE}|"({NAMES})\s*:\s*{VALUE}|(?<![\w"])({NAMES})"\s*:\s*{VALUE}', re.I
)
QUOTE = r'(?<!\\)"'  # a quote that is not escaped
AFTER = r"[\s.,;:{}\[\]`]*"  # what can follow a value, right or wrong
NEXT_ITEM = re.compile(rf'{QUOTE}[\s.,;]*"|(?<=[?.!])[\s,;]+"|(?<=[?.!])"[\s.,;]*(?=[A-Z])')
GARBLED = re.compile(rf'{QUOTE}[\s.,;:]*"|{QUOTE}\s*[:\[{{]|[?.!]\s*[,;]+\s*"|[?.!]"[\s.,;]*[A-Z\[]')
PARTS = ("missing", "add", "rewrite", "plain")


def read(answer: str, example: dict, cut=False) -> tuple[dict, bool]:
    """The review as data, and whether something is missing from it.

    A model can repeat the example from the request before its own answer, so the version that says most counts.
    """
    whole, end, mistake = [], 0, ""
    for bracket in re.finditer(r"[{\[]", answer):  # also skips ```json and any words before it
        if bracket.start() < end:
            continue
        try:
            value, end = json.JSONDecoder(strict=False).raw_decode(answer, bracket.start())
        except ValueError as err:
            mistake = mistake or f"{err.msg}, character {err.pos}"
            continue
        if isinstance(value, list) and any(isinstance(v, dict) and "line" in v for v in value):
            value = {"notes": value}  # only the list of notes
        if isinstance(value, dict) and isinstance(value.get("notes"), list):
            whole.append(value)
    mended, cut = _mend(answer, cut)
    for data in (*whole, mended):
        data["notes"] = [note for note in data["notes"] if isinstance(note, dict) and not _same(note, example)]
    amount = lambda data: (len(data["notes"]), len(json.dumps([data.get("overview"), data.get("steps")])))
    best = max(whole, key=amount, default=None)
    if best and amount(best) >= amount(mended):
        return best, "overview" not in best and (cut or "overview" in answer)
    missing = cut or not (mended.get("overview") and mended.get("steps") and all(map(_useful, mended["notes"])))
    log.warning(
        "AI review was not valid JSON (%s). Read %d notes field by field. Something is missing: %s",
        mistake or "no JSON", len(mended["notes"]), missing,
    )  # fmt: skip
    mended["notes"] = [note for note in mended["notes"] if _useful(note)]
    return mended, missing


def _same(note, example) -> bool:
    return all(note.get(part) == example[part] for part in ("line", "missing"))


def _useful(note) -> bool:
    return bool(note.get("line") is not None and note.get("note") and (note.get("good") is True or any(note.get(p) for p in PARTS)))


def _mend(answer: str, cut: bool) -> tuple[dict, bool]:
    """Every field that can be read, and whether the answer stopped too early."""
    data, fields, new = {"notes": []}, list(FIELD.finditer(answer)), True
    for field, following in zip(fields, [*fields[1:], None]):
        name = next(filter(None, field.groups())).lower()
        raw = answer[field.end() : following.start() if following else None].strip()
        stopped = not following and "}" not in raw
        cut = cut or stopped
        if not following:
            raw = raw[: raw.rfind("}") + 1] or raw  # words can follow the JSON
        begins, new = new, "{" in re.split(r'["\]]', raw)[-1]  # a bracket after the value starts the next note
        if name == "notes":  # its value is the fields that follow
            continue
        value = _items(raw) if name in ("add", "steps") else None if stopped else _value(raw)
        if name in ("overview", "steps"):
            data[name] = max(data.get(name), value if isinstance(value, (str, list)) else None, key=lambda v: len(v or ""))
            continue
        if begins or not data["notes"] or name in data["notes"][-1]:
            data["notes"].append({})
        data["notes"][-1][name] = value
    return data, cut


def _value(raw: str):
    """The text, number or true/false of one field, or None when it is garbled."""
    text = re.fullmatch(rf'(")?(.*){QUOTE}{AFTER}', raw, re.S)
    if text:
        return _clean(text[2] if text[1] else text[2].lstrip(" .,;:"))
    simple = re.match(r"(true|false|null|\d+)\b", raw, re.I)
    return json.loads(simple[1].lower()) if simple else None


def _items(raw: str) -> list[str]:
    """The complete texts of a list."""
    body = re.sub(r'^\[?\s*(?:"|[\s.,;:]*)', "", raw)
    closed = re.search(rf"{QUOTE}\s*\]|{QUOTE}{AFTER}$", body)
    items = NEXT_ITEM.split(body[: closed.start()] if closed else body)
    texts = [re.sub(r"(?<=[?!.])[.,;]+$", "", text) for text in map(_clean, items if closed else items[:-1]) if text]
    return [text for text in texts if re.search(r"\w{2}", text)]


def _clean(text: str) -> str | None:
    """The words of a JSON string, or None when it holds pieces of the JSON around it."""
    text = re.split(rf'{QUOTE}[\s.,;]*"\w+"\s*:', text)[0]  # a field nobody asked for
    if len(re.findall(QUOTE, text)) % 2:  # one quote too many at the start or the end
        text = re.sub(rf"^\"|{QUOTE}$", "", text, count=1)
    if len(re.findall(QUOTE, text)) % 2 or GARBLED.search(text):
        return None
    text = re.sub(r'\\(?!["\\/bfnrt]|u[0-9a-fA-F]{4})', "", text)  # a backslash that JSON does not know
    try:
        return json.loads('"' + re.sub(QUOTE, r'\\"', text) + '"', strict=False)
    except ValueError:
        return None
