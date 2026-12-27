"""Token-aware ASR comparison. Scores describe alignment, not severity."""
from dataclasses import dataclass
from difflib import SequenceMatcher
import json
import re
import unicodedata

from ..engines.interjections import spoken
from ..settings import BASE_DIR

DICTIONARY = BASE_DIR / ".local-state" / "review-dictionary.json"

_TOKEN = re.compile(r"[+-]?\d+(?:\.\d+)?%?|[a-z]+(?:'[a-z]+)*|[^\W_]", re.UNICODE)
_FILLER = re.compile(r"哦|啊|嗯|呃|呀|哇|唉|哎|哈|呵|嘿|嘻|ugh+|uhm+|um+|wow+|woo+|ha|(?:ha|he|ho){2,}")
_NEGATIVE = set("不没无勿别莫未非禁") | {"no", "not", "never", "neither", "without", "cannot"}
_SOUNDS = {"oh": "哦", "ah": "啊", "uh": "呃", "hmm": "嗯", "mm": "嗯", "噢": "哦", "喔": "哦"}
_HOMOPHONES = {"their": "there", "they're": "there", "hear": "here", "write": "right", "too": "to"}


@dataclass
class Comparison:
    category: str
    score: int | None
    issues: list[str]
    critical: bool = False
    tail_missing: bool = False
    positions: tuple[int, ...] = ()


def tokens(text):
    import cn2an
    text = spoken(unicodedata.normalize("NFKC", text)).casefold().replace("’", "'").replace("−", "-")
    text = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", text)
    text = re.sub(r"(?<![a-z])(no{3,}|wo{3,}w|ple{3,}ase|wha{3,}t)(?![a-z])",
                  lambda m: re.sub(r"(.)\1{2,}", r"\1", m[0]), text)
    text = cn2an.transform(text, "cn2an")
    text = re.sub(r"\b(can't|cannot|won't|shan't)\b",
                  lambda m: {"won't": "will not", "shan't": "shall not"}.get(m[0], "can not"), text)
    text = re.sub(r"n['’]t\b", " not", text)
    return [_SOUNDS.get(t, t) for t in _TOKEN.findall(text)]


def important(t):
    return t in _NEGATIVE or any(c.isdigit() for c in t)


def same_sound(a, b):
    if important(a) or important(b):
        return False
    if re.fullmatch("[一-龥]", a) and re.fullmatch("[一-龥]", b):
        from pypinyin import Style, lazy_pinyin
        return lazy_pinyin(a, style=Style.TONE3) == lazy_pinyin(b, style=Style.TONE3)
    return _HOMOPHONES.get(a, a) == _HOMOPHONES.get(b, b)


def display(parts):
    return " ".join(parts) if all(p.isascii() for p in parts) else "".join(parts)


def dictionary():
    if not DICTIONARY.is_file():
        return {}
    entries = json.loads(DICTIONARY.read_text(encoding="utf-8-sig"))
    if not isinstance(entries, dict):
        raise ValueError("Expected an object")
    rules = {}
    for name, variants in entries.items():
        if not isinstance(variants, list):
            raise ValueError("Expected an array of pronunciations")
        for value in [name, *variants]:
            if not isinstance(value, str) or not (parts := tuple(tokens(value))):
                raise ValueError("Empty pronunciation")
            if rules.setdefault(parts, name) != name:
                raise ValueError("Conflicting pronunciations")
    return dict(sorted(rules.items(), key=lambda pair: -len(pair[0])))


def apply_rules(parts, rules):
    if not rules:
        return parts
    result = []
    i = 0
    while i < len(parts):
        for pattern, name in rules.items():
            if tuple(parts[i:i + len(pattern)]) == pattern:
                result.append(name)
                i += len(pattern)
                break
        else:
            result.append(parts[i])
            i += 1
    return result


def analyze(text, transcript):
    rules = dictionary()
    names = set(rules.values())
    target = apply_rules(tokens(text), rules)
    heard = apply_rules(tokens(transcript), rules)
    if not target:
        return Comparison("其他", None, ["缺少可比对的台词"])
    fillers = [t not in names and bool(_FILLER.fullmatch(t)) for t in target]
    if all(fillers):
        laugh = re.fullmatch(r"(?:[哈呵嘻嘿]{2,}|(?:ha|he|ho){2,})+", "".join(target))
        extra = [t for t in heard if t in names or not _FILLER.fullmatch(t)]
        issues = [f"疑似额外台词「{display(extra)}」"] if extra else []
        return Comparison("笑声" if laugh else "语气词", None, issues)
    category = "混合台词" if any(fillers) else "普通台词"
    if not heard:
        return Comparison(category, 0, ["未识别到台词"], True)
    # Align equivalent pronunciations in context without dropping whole words.
    if len(target) == len(heard):
        heard = [a if a == b or (a not in names and b not in names and same_sound(a, b)) else b
                 for a, b in zip(target, heard)]
    diff = SequenceMatcher(None, target, heard, autojunk=False)
    urgent, notes = [], []
    positions = []
    tail = False
    for kind, i, j, k, l in diff.get_opcodes():
        if kind == "equal":
            continue
        missing, added = target[i:j], heard[k:l]
        positions.append(k)
        key = any(map(important, missing + added))
        if kind == "delete":
            tail = j == len(target)
            message = f"疑似漏读「{display(missing)}」"
        elif kind == "insert":
            repeated = (len(added) >= 2 or added[0].isascii()) and (
                heard[max(0, k - len(added)):k] == added or heard[l:l + len(added)] == added)
            message = ("疑似重复朗读" if repeated else "疑似多读") + f"「{display(added)}」"
        else:
            message = f"「{display(missing)}」识别为「{display(added)}」"
        if names.intersection(missing + added):
            urgent.append("专名差异 · " + message)
        elif key:
            urgent.append("数字或否定词差异 · " + message)
        elif max(len(missing), len(added)) >= 3:
            urgent.append("连续差异 · " + message)
        else:
            notes.append(message)
    score = round(100 * diff.ratio())
    return Comparison(category, score, (urgent + notes)[:4], bool(urgent) or score < 60, tail, tuple(positions))


def compare(text, transcript):
    result = analyze(text, transcript)
    return result.score, result.issues
