"""Token-aware ASR comparison. Scores describe alignment, not severity."""
from difflib import SequenceMatcher
import json
import re
import unicodedata

from ..engines.interjections import spoken
from ..settings import BASE_DIR
from .models import Comparison, Finding

DICTIONARY = BASE_DIR / ".local-state" / "review-dictionary.json"

_TOKEN = re.compile(r"[+-]?\d+(?:\.\d+)?%?|[a-z]+(?:'[a-z]+)*|[^\W_]", re.UNICODE)
_FILLER = re.compile(r"哦|啊|嗯|呃|呀|哇|唉|哎|哈|呵|嘿|嘻|ugh+|uhm+|um+|wow+|woo+|ha|(?:ha|he|ho){2,}")
_NEGATIVE = set("不没无勿别莫未非禁") | {"no", "not", "never", "neither", "without", "cannot"}
_SOUNDS = {"oh": "哦", "ah": "啊", "uh": "呃", "hmm": "嗯", "mm": "嗯", "噢": "哦", "喔": "哦"}
_HOMOPHONES = {"their": "there", "hear": "here", "write": "right", "too": "to"}


_EXPAND = {
    "i'm": "i am", "im": "i am", "let's": "lets", "ok": "okay", "alright": "all right",
    "you're": "you are", "we're": "we are", "they're": "they are",
    "can't": "can not", "cannot": "can not", "won't": "will not", "shan't": "shall not",
    "dont": "do not", "doesnt": "does not", "didnt": "did not", "isnt": "is not",
    "wasnt": "was not", "wouldnt": "would not", "couldnt": "could not", "shouldnt": "should not",
}
for pronoun in ("i", "you", "we", "they"):
    _EXPAND[pronoun + "'ve"] = pronoun + " have"
for pronoun in ("i", "you", "we", "they", "he", "she", "it"):
    _EXPAND[pronoun + "'ll"] = pronoun + " will"

_UNITS = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
          "fifteen sixteen seventeen eighteen nineteen").split()
_NUMBERS = {word: str(i) for i, word in enumerate(_UNITS)}
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
_NUMBERS.update({word: str(i * 10) for i, word in enumerate(_TENS, 2)})


def tokens(text):
    return normalized(text)[0]


def raw_tokens(text):
    import cn2an
    text = spoken(unicodedata.normalize("NFKC", text)).casefold().replace("’", "'").replace("−", "-")
    text = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", text)
    text = re.sub(r"(?<![a-z])(no{3,}|wo{3,}w|ple{3,}ase|wha{3,}t)(?![a-z])",
                  lambda m: re.sub(r"(.)\1{2,}", r"\1", m[0]), text)
    return _TOKEN.findall(cn2an.transform(text, "cn2an"))


def normalized(text):
    """Keep source token offsets when expanding contractions or joining numerals."""
    raw = raw_tokens(text)
    parts, offsets = [], []
    for i, word in enumerate(raw):
        if i and raw[i-1] in _TENS and word in _UNITS[1:10]:
            parts[-1] = str(int(parts[-1]) + int(_NUMBERS[word]))
            continue
        expansion = _EXPAND.get(word, _NUMBERS.get(word, _SOUNDS.get(word, word)))
        if expansion.endswith("n't"):
            expansion = expansion[:-3] + " not"
        for part in expansion.split():
            parts.append(part)
            offsets.append(i)
    return parts, offsets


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


def apply_rules(parts, rules, offsets=None):
    if not rules:
        return parts
    result = []
    source = []
    i = 0
    while i < len(parts):
        if offsets is not None:
            source.append(offsets[i])
        for pattern, name in rules.items():
            if tuple(parts[i:i + len(pattern)]) == pattern:
                result.append(name)
                i += len(pattern)
                break
        else:
            result.append(parts[i])
            i += 1
    if offsets is not None:
        offsets[:] = source
    return result


def analyze(text, transcript):
    rules = dictionary()
    names = set(rules.values())
    target = apply_rules(tokens(text), rules)
    heard, offsets = normalized(transcript)
    heard = apply_rules(heard, rules, offsets)
    if not target:
        return Comparison("其他", None, [Finding("no_text", "缺少可比对的台词")])
    fillers = [t not in names and bool(_FILLER.fullmatch(t)) for t in target]
    if all(fillers):
        laugh = re.fullmatch(r"(?:[哈呵嘻嘿]{2,}|(?:ha|he|ho){2,})+", "".join(target))
        extra = [t for t in heard if t in names or not _FILLER.fullmatch(t)]
        issues = [Finding("extra_speech", f"疑似额外台词「{display(extra)}」")] if extra else []
        return Comparison("笑声" if laugh else "语气词", None, issues)
    category = "混合台词" if any(fillers) else "普通台词"
    if not heard:
        return Comparison(category, 0, [Finding("unheard", "未识别到台词")], True, differences=(("unheard",),))
    # Align equivalent pronunciations in context without dropping whole words.
    if len(target) == len(heard):
        heard = [a if a == b or (a not in names and b not in names and same_sound(a, b)) else b
                 for a, b in zip(target, heard)]
    diff = SequenceMatcher(None, target, heard, autojunk=False)
    urgent, notes = [], []
    short = len(target) <= 3 and bool(re.search("[a-zA-Z]", text))
    differences = []
    single_substitution = False
    tail = False
    for kind, i, j, k, l in diff.get_opcodes():
        if kind == "equal":
            continue
        missing, added = target[i:j], heard[k:l]
        differences.append((kind, i, tuple(missing), tuple(added)))
        position = offsets[k] if k < len(offsets) else None
        code = kind
        key = any(map(important, missing + added))
        if kind == "delete":
            tail = j == len(target)
            message = f"疑似漏读「{display(missing)}」"
        elif kind == "insert":
            repeated = (len(added) >= 2 or added[0].isascii()) and (
                heard[max(0, k - len(added)):k] == added or heard[l:l + len(added)] == added)
            if repeated:
                code = "repeat"
            message = ("疑似重复朗读" if repeated else "疑似多读") + f"「{display(added)}」"
        else:
            single_substitution = len(missing) == len(added) == 1
            message = f"「{display(missing)}」识别为「{display(added)}」"
        if names.intersection(missing + added):
            urgent.append((Finding("name", "专名差异 · " + message), position))
        elif key:
            urgent.append((Finding("key", "数字或否定词差异 · " + message), position))
        elif max(len(missing), len(added)) >= 3:
            urgent.append((Finding("consecutive", "连续差异 · " + message), position))
        else:
            notes.append((Finding(code, message), position))
    score = round(100 * diff.ratio())
    # A single ordinary ASR substitution dominates the ratio on very short lines.
    uncertain = short and len(differences) == 1 and single_substitution
    critical = bool(urgent) or (score < 60 and not uncertain)
    shown = (urgent + notes)[:4]
    return Comparison(category, score, [finding for finding, _ in shown], critical, tail,
                      tuple(position for _, position in shown if position is not None), tuple(differences))


def compare(text, transcript):
    result = analyze(text, transcript)
    return result.score, result.issues
