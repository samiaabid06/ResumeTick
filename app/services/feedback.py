"""Teaches people how to fix a weak line, without AI. The wording is in app/data/feedback.json.

A note has the same parts whether it comes from these built-in checks or from the AI:

  note     the problem in a few words
  missing  what a recruiter cannot tell from the line
  add      questions that help the person find the missing facts
  rewrite  the line with a clear start, and [blanks] for facts only the person knows
  plain    a version for someone who has no numbers, or ""
  good     True when the line needs no work
  kind     which check found the problem

The original line is not part of a note. Pages always show the stored one.
"""

import json
import re
from collections import Counter
from dataclasses import dataclass, field

from .. import config
from . import matcher

DATA = json.loads((config.APP_DIR / "data" / "feedback.json").read_text(encoding="utf-8"))
TOPICS = {
    name: {**t, "pattern": re.compile(rf"\b(?:{t['words']})\b", re.I), "titles": re.compile(rf"\b(?:{t['title']})\b", re.I)}
    for name, t in DATA["topics"].items()
}

PLACEHOLDER = re.compile(r"\[[^\[\]]{3,}\]")
NUMBER = re.compile(r"\d")
YEAR = re.compile(r"\b(?:19|20)\d\d\b")
LONG = 38  # words

DUTY = r"responsible for|duties included|in charge of"
WORKED = r"worked on|working on"
HELPED = r"helped (?:with|in|to)|involved in|participated in|assisted (?:with|in)|part of"
WEAK_START = re.compile(rf"^(?:i\s+)?(?:was\s+)?(?:({DUTY})|({WORKED})|({HELPED}))\s+", re.I)
EXTRA_START = re.compile(r"^(?:(?:i(?: have)?|successfully|actively|effectively|efficiently|also)\s+)+", re.I)
USED = re.compile(r"^(?:used|using|utili[sz]ed|worked with|applied|knowledge of|familiar with|experience (?:in|with))\s+", re.I)
TOGETHER = re.compile(r"^(?:worked|coordinated|co-ordinated|collaborated|communicated|liaised|interacted)\s+(?:closely\s+)?with\s+(?!\w+ to )", re.I)
GROUP = re.compile(r"hackathon|competition|contest|olympiad|clubs?\b|team|committee|events?\b|fest|camp|drive|community|society|program|workshop|conference|seminar|chapter|project", re.I)
JOINED = re.compile(r"^(?:participated in|took part in|involved in|(?:a\s+)?(?:part|member) of)\s+", re.I)
WITH_SOMEONE = re.compile(r"^(?:assisted|helped|supported)\s+(?P<who>(?:the\s+|my\s+)?(?:\w+\s+){1,4}?)(?:in|with|to)\s+(?P<what>\w+.*)", re.I)
MY_JOB = re.compile(r"^my (?:\w+ )?(?:role|responsibilit(?:y|ies)|job|dut(?:y|ies)|work|tasks?) (?:was|were|is|are|included?s?)(?: to)?\s+", re.I)
AIM = re.compile(r"^(?:the|this|its?|our) .{0,40}?\b(?:aims?|aimed|objective|goal|purpose)\b.{0,30}? to (.+)", re.I)
LEARNED = re.compile(
    r"^(?:learn(?:ed|t)|studied|(?:gained|attended|completed)\s+(?:[\w-]+\s+)*?(?:experience|knowledge|exposure|skills?|workshops?|courses?|"
    r"training|seminars?|webinars?|certifications?)\s+(?:in|of|with|on|about|to))\s+(?:about\s+)?", re.I,
)
IT_DOES = re.compile(r"^(?:the|this|it is an?|this is an?)\s+((?:\w+\s+){1,4}?)(?:that\s+|which\s+)?((?!is\b|was\b)\w+s\b\s.+)", re.I)

# "Improved efficiency" is a claim. "Used by the sales team" is something that can be checked.
BETTER = r"(?:improv|increas|enhanc|boost|optimi[sz]|streamlin|ensur|accelerat|maximi[sz])\w*"
CLAIM_FIRST = re.compile(rf"^{BETTER}\b", re.I)
CLAIM_LAST = re.compile(
    rf"(?:,\s*(?:and\s+|thereby\s+|thus\s+)?|\s+to\s+(?:help\s+)?|\s+and\s+|\s+which\s+)"
    rf"((?:{BETTER}|reduc\w+|enabl\w+|facilitat\w+|supporting|driving|helping|leading to|resulting in)\b.*)$", re.I,
)
PROOF = re.compile(
    r"\b(?:used by|adopted|replac(?:ed|ing)|won|winner|selected|published|sav(?:ed|ing)|so that|letting|"
    r"which (?:let|helped|saved|cut|replaced|showed))\b", re.I,
)
AUDIENCE = re.compile(
    r"\bfor (?P<the>the |our |my |an? )?(?P<who>(?:[\w&'-]+ ){0,2}(?:teams?|departments?|managers?|clients?|customers?|company|"
    r"colleges?|schools?|students?|offices?|users|faculty|editors?|staff|committee|club|patients|stores?))\b"
    r"(?<!for (?:client|school|office|editor))(?<!for (?:manager|college|student))(?<!for customer)(?<!for store)", re.I,
)
BUSY = ("support", "social", "finance", "hr", "sales", "office", "reports", "teaching", "events", "general")  # work that repeats every week
MAKING = ("ml", "mobile", "web", "reports", "data", "docs", "testing", "automation", "devops", "research", "software", "design")
SMALL = "the|an?|my|our|his|her|their|its|this|that|these|those|and|or|of|for|to|in|on|with|by|from|at|as|using|into|over|each|every|per|which|who|all|both"


# --- Verb forms: "making" and "make" both become "made" ---

PAST, DOING = {}, {}


def _learn(verb, past=""):
    stem = verb[:-1] if re.search(r"[^e]e$", verb) else verb + verb[-1] * (verb in DATA["doubled"].split())
    PAST[verb] = past or (verb[:-1] + "ied" if re.search(r"[^aeiou]y$", verb) else stem + "ed")
    DOING[stem + "ing"] = PAST[verb]


for _verb in DATA["verbs"].split() + [v for v in DATA["doubled"].split() if v not in DATA["irregular"]]:
    _learn(_verb)
for _verb, _past in DATA["irregular"].items():
    _learn(_verb, _past)
BASE = {past: verb for verb, past in PAST.items()}

# A countable thing right after the action, such as "Managed social media accounts".
COUNT = re.compile(
    rf"(?P<before>(?:^|, and |, | and )(?P<verb>\w{{2,}}ed|{'|'.join(set(PAST) | set(BASE))})(?P<more> up| out)? )"
    r"(?:(?:various|multiple|several|many|different|some|numerous) )?"
    rf"(?P<what>(?:(?!(?:{SMALL})\b)[a-z][\w/&'+#-]* ){{0,3}}?"
    rf"(?:(?P<noun>{'|'.join(DATA['countable'].split())})|(?P<amount>{'|'.join(DATA['amounts'])})(?! (?:{'|'.join(DATA['not_amounts'].split())})\b)))\b(?! (?!using|including|showing|covering)\w+ing\b)",
    re.I,
)


@dataclass
class About:
    """What the whole resume says, so advice can fit the person and not repeat itself."""

    role: str = ""
    listed: list = field(default_factory=list)  # skills in the Skills section
    shown: list = field(default_factory=list)  # skills named in the work lines
    proof: str = ""  # the first strong work line
    seen: Counter = field(default_factory=Counter)  # advice already given
    claim: str = ""  # the claim in the line being read, such as "improving efficiency"


def make(note, missing="", add=(), rewrite="", plain="", good=False, kind="") -> dict:
    return {"note": note, "missing": missing, "add": list(add), "rewrite": rewrite, "plain": plain, "good": good, "kind": kind}


def has_result(text: str) -> bool:
    return bool(NUMBER.search(YEAR.sub("", text)))


def topic_of(text: str, title: str = "", project: bool = False) -> str:
    """What the line is about. The action and the first thing it was done to count most, then the rest, then the title."""
    text = WEAK_START.sub("", EXTRA_START.sub("", text))
    head = re.split(r"\s(?:for|in|with|using|by|to|from|on|at|of)\s", text)[0]
    first = re.split(r",| and ", head)[0]

    def points(topic):
        find = lambda where: len({w.lower() for w in topic["pattern"].findall(where)})
        return 2 * find(first) + 2 * find(head) + find(text) + 6 * bool(topic["pattern"].match(text))

    # In a project, "attendance" or "invoices" is what the app is about, not the kind of work.
    for names in (MAKING, TOPICS) if project else (TOPICS,):
        for score in (points, lambda topic: len(topic["titles"].findall(f"{title} {text}"))):
            best = max(names, key=lambda name: score(TOPICS[name]))
            if score(TOPICS[best]):
                return best
    return "general"


# --- Notes for lines about work ---


def guide(text: str, title: str = "", project: bool = False, about: About | None = None) -> dict:
    """The note for one line about work."""
    about = about or About()
    topic = TOPICS[topic_of(text, title, project)]
    kind, base = _start(text, topic, _name(title) if project else "", project)
    end = "." if text.rstrip().endswith(".") else ""
    if len(text.split()) > LONG:
        return _long(text, base, end, about)
    if has_result(text) and not WEAK_START.match(text):
        return make("Strong line. It says what you did and backs it with a number.", good=True, kind="strong")
    if kind == "clear" and PROOF.search(text):
        return make("Clear line. It says what you did and what came of it.", good=True, kind="strong")
    claim = ""
    if kind == "clear" and CLAIM_FIRST.match(base):
        return _better(base, end)
    if kind == "clear" and CLAIM_LAST.search(base):
        found = CLAIM_LAST.search(base)
        if re.match(r"\w+ed\b", found[1]) and "which" not in found.group()[:8]:  # "and improved the design" is a second action
            return _better(base, end)
        kind, base, claim = "claim", base[: found.start()], found[1]
    about.claim = claim

    with_number, count, many = _count(base, topic)
    audience = AUDIENCE.search(text)
    who = audience and ("the " if not audience["the"] and audience["who"].split()[-1] in ("team", "company", "department") else audience["the"] or "") + audience["who"]
    words = {
        "it": "them" if many else "it", "they": "they" if many else "it", "were": "were" if many else "was",
        "people": who or "people",
    }  # fmt: skip
    words["reader"] = "they" if who else topic["reader"].format(**words)
    words["who"] = who or topic["reader"].format(**words)
    fill = lambda parts, line: "".join(
        p.format(**words) if isinstance(p, str) else "" if re.search(p[1], line, re.I) else p[0].format(**words) for p in parts
    )

    if kind == "clear":
        actions = [w for w in re.findall(r"(?:^|, and |, | and )(\w+)", text) if w.lower() in BASE or w.lower() in DOING]
        kind = "short" if len(text.split()) < 5 else "tasks" if len(actions) > 2 else "clear"
    asks = _asks(kind, topic, text, count, bool(who), about, project)
    gaps = [gap.format(**words) for gap, _ in asks if gap][:3]
    note, missing = _say(kind, topic, base, claim or text, gaps, about)
    result, plain = fill(topic["result"], with_number), base + fill(topic["plain"], base)
    if kind in SPECIAL_ENDS:
        result, more = SPECIAL_ENDS[kind]
        if kind == "learned" and ", and used it for [" in base:
            more = ", and used it in [project or task], so that [what became easier]"
        elif base.endswith("on [which project]"):
            more = ", so that [what became easier]"
        plain = (re.split(r" by \[|, and used it for \[", base)[0] if kind == "learned" else base) + more.format(it="them" if len(_tools(text)) > 1 else "it")
    if has_result(text):  # a number is there already, so the start is the only problem
        with_number, result, plain = base, "", ""
    return make(note.format(**words), missing, [ask.format(**words) for _, ask in asks], with_number + result + end, plain + end if plain else "", kind=kind)


def _start(text, topic, project, in_project=False):
    """What kind of line this is, and the same line with a clear action first."""
    text = EXTRA_START.sub("", re.sub(r"\s+", " ", text).strip().rstrip(" .;,"))
    text = text[:1].upper() + text[1:]
    own = f"[What you did yourself, such as {topic['example']}]"
    weak, joined = WEAK_START.match(text), JOINED.match(text)
    if joined and (GROUP.search(text[joined.end() :]) or re.match("participated|took", text, re.I)):
        demo = re.search(r"hackathon|competition|contest|project", text, re.I)
        return "joined", f"{'[What you did yourself, such as built the demo]' if demo else own} in {_the(text[joined.end() :])}"
    if weak:
        rest, kind = text[weak.end() :], "duty" if weak[1] else "worked" if weak[2] else "helped" if re.search("help|assist", weak[3], re.I) else "involved"
        verb, what = _action(rest, weak.group().lower().endswith("to "))
        what = _also_past(what)
        if kind in ("helped", "involved"):
            return kind, f"{verb} [which part] of {_the(what)}" if verb else f"{own} for {_the(rest)}"
        if verb:
            return kind, f"{verb} {what}"
        return kind, f"Handled {what}" if kind == "duty" else f"[{topic['part']}] {_the(what)}"
    helped, my_job = WITH_SOMEONE.match(text), MY_JOB.match(text)
    if helped:
        verb, what = _action(helped["what"], True)
        if verb:
            return "helped", f"{verb} [which part] of {_the(what)} with {_the(helped['who'].strip())}"
    if my_job:
        verb, what = _action(text[my_job.end() :], True)
        return "duty", f"{verb or 'Handled'} {_also_past(what, True)}"
    if re.match(r"we ", text, re.I):
        verb, _, what = text[3:].partition(" ")
        return "we", f"{verb.capitalize()} [which part] of {_the(what)}"
    if TOGETHER.match(text):
        return "together", f"{own} with {text[TOGETHER.match(text).end() :]}"
    for pattern, kind, start in ((USED, "used", "Used {} to [what you built or found out]"), (LEARNED, "learned", "Learned {} by [what you built or fixed with it]")):
        found = pattern.match(text)
        purpose = re.search(r" (?:to|for) (?!(?:the |my |a |this )?(?:projects?|work|tasks?|purpose|course)\b)", text)
        if found and re.match("attended|completed", text, re.I):
            course = re.sub(r"^(\w+) (?=(?:workshop|course|seminar|webinar)\b)", r"\1 a ", text)
            return kind, f"{course}, and used it for [what you built or fixed with it]"
        if found and purpose and kind == "used" and topic is TOPICS["general"]:
            return kind, f"{text} on [which project]"
        if found and not purpose:
            return kind, start.format(text[found.end() :]).replace("with it]", f"with {'them' if len(_tools(text)) > 1 else 'it'}]")
    does, aim = IT_DOES.match(text), AIM.match(text)
    part = topic["part"] if "built" in topic["part"].lower() else TOPICS["software"]["part"]
    if aim:
        return "project", f"[{part}] [what you made] to {aim[1]}"
    if does:
        return "project", f"[{part}] {_a(does[1].strip())} that {does[2]}"
    if project:  # "Deployed it" says more with the project's name
        text = re.sub(r"^(\w+) it\b", rf"\1 {project}", text)
    verb, what = _action(text)
    if verb:
        return "clear", f"{verb} {what}"
    first = text.split()[0]
    if first.lower() in PAST or first.lower() in BASE or first.lower().endswith("ed"):
        return "clear", text
    if re.match(rf"(?:{SMALL}|it|we|i|there)\b", text, re.I):
        return "area", f"[{topic['part']}] [what it was] using [tools]"
    keep = matcher.find_skills(first) or not first[1:2].islower()
    thing = text if keep else first.lower() + text[len(first) :]
    return ("project", f"[{part}] {_a(thing)}") if in_project else ("area", f"[{part}] {thing}" if part == topic["part"] else f"Handled {thing}")


def _action(text, plain_verb=False):
    """"making and sending reports" gives ("Made and sent", "reports"), or ("", text) when no known action starts it."""
    out, end = "", 0
    for word in re.finditer(r"(\w+)(, and | and |, | )", text):
        past = DOING.get(word[1].lower()) or plain_verb and PAST.get(word[1].lower())
        if not past or word.start() != end:
            break
        out, end = out + past + word[2], word.end()
        if word[2] == " ":
            if re.match(r"(?:activities|sessions?|tasks|work|process|programs?|materials?|purposes?|team|for|of|in|and)\b", text[end:], re.I):
                break  # "training sessions" is a thing, not an action
            return out[0].upper() + out[1:].strip(), text[end:]
    return "", text


def _also_past(text, plain_verb=False):
    """The same change for actions later in the line: "calls and updating records"."""
    change = lambda w: w[1] + (DOING.get(w[2].lower()) or plain_verb and PAST.get(w[2].lower()) or w[2])
    return re.sub(r"(, and | and |, )(\w+)(?= \w)", change, text)


def _the(what):
    return what if re.match(rf"(?:{SMALL})\b", what, re.I) else "the " + what


def _a(what):
    return what if re.match(rf"(?:{SMALL})\b", what, re.I) or what.split()[0].endswith("s") else ("an " if what[0].lower() in "aeiou" else "a ") + what


def _name(title):
    """The project's own name, without its tools or dates."""
    name = re.split(r"\s*[|:(]|\s+[–—-]\s+", title)[0].strip()
    if not 0 < len(name.split()) <= 7:
        return ""
    return ("the " if re.search(r" (?:system|app|application|engine|tracker|website|portal|platform|tool|bot|chatbot|model|dashboard|game|project)$", name, re.I) else "") + name


def _count(base, topic):
    """The line with [number] where one belongs, the question that asks for it, and whether it is about several things."""
    asks = []

    def add(found):
        verb, what = found["verb"].lower(), found["what"]
        noun = (found["noun"] or "").lower()
        if found["amount"]:
            what = f"{DATA['amounts'][found['amount'].lower()]} {what}"
        verb = BASE.get(verb) or (verb if verb in PAST else "")
        per = next((per for per, nouns in DATA["per"].items() if noun in nouns.split() and any(topic is TOPICS[t] for t in BUSY)), "")
        more = found["more"] or ""
        said = f"how many you {PAST[verb]}{more}" if verb and noun else "how much there was"
        asks.append((said, f"How many {what} did you {verb}{more}{per}?" if verb else f"How many {what} were there?"))
        return f"{found['before']}[number] {what}"

    text = COUNT.sub(add, base, count=2) if not has_result(base) else base
    many = bool(re.search(rf"^\S+ (?:and \S+ )?(?:\S+ ){{0,4}}?(?:{'|'.join(DATA['countable'].split())})\b", base, re.I))
    return text, asks[0] if asks else None, many


def _asks(kind, topic, text, count, audience, about, project):
    """Four questions that fit this line. What was asked before comes last."""
    tools = _tools(text)
    first, rest = [], []
    if kind in ("used", "learned"):
        named, them = _list(tools[:2]) or "it", "them" if len(tools) > 1 else "it"
        first = [("what you made or found out", f"What did you build, fix or find out with {named}?")]
        first += [(f"which parts of {them} you know", f"Which parts of {t} did you use, such as {DATA['tool_parts'][t]}?") for t in tools if t in DATA["tool_parts"]][:1]
    elif kind in ("joined", "together"):
        first = [
            ("what you did yourself", "What did you make, plan or solve yourself?"),
            ("how big the group was", "How many people were involved, and what was your part?"),
            ("how it turned out", "How did it end: a finished piece of work, a prize or good feedback?"),
        ]
    elif count and not has_result(text):
        first = [count]
    if kind == "tasks":
        first = [("which task mattered most", "Which of these tasks mattered most? Put that one first."), *first]
    for gap, ask, *skip in topic["ask"]:
        if skip and (audience if skip[0] == "AUDIENCE" else re.search(skip[0], text, re.I)):
            continue
        rest.append((gap, ask))
    given = topic.get("count")
    if given and kind not in ("joined", "together") and not count and not has_result(text) and not re.search((given[2:] or ["$^"])[0], text, re.I):
        rest.insert(1, tuple(given[:2]))
    if kind in ("joined", "together"):
        rest = [item for item in rest if "yourself" not in item[0]]  # that was asked first
    if kind in ("used", "learned"):
        rest = [("who needed it", "Who needed it, and what did they do with it?"), ("where to see it", "Can someone see it? Add a link or the project's name.")]
    if kind == "claim":
        first = [("how you know this", "What exactly got better, and how do you know: a count, a time or what people said?"), *first]
        if re.match("ensur", about.claim, re.I):
            first[0] = ("how you checked it", "How did you check it, and how many mistakes did you find or prevent?")
    rest.sort(key=lambda item: about.seen[item[1]])  # stable, so the best unused question stays first
    if kind in ("worked", "helped", "involved", "we", "project"):
        mine = next((item for item in rest if "yours" in item[0]), ("which part was yours", "Which part did you do yourself?"))
        first, rest = [mine, *first], [item for item in rest if item != mine]
    asks = (first + rest)[:4]
    for _, ask in asks:
        about.seen[ask] += 1

    # One last question that ties the line to the rest of the resume or to the role.
    known = [t for t in topic["tools"] if t in about.listed][:2]
    topics, link = DATA["roles"].get(about.role, ([], ""))
    if not tools and known and about.seen["tools"] < 2:
        about.seen["tools"] += 1
        asks[3:] = [("", f"Your skills list has {' and '.join(known)}. Did you use {'either of them' if len(known) > 1 else 'it'} here?")]
    elif link and not project and about.seen["role"] < 2 and not any(TOPICS[t]["pattern"].search(text) for t in topics):
        about.seen["role"] += 1
        asks[3:] = [("", f"Did this work involve {link}? Say so, because {about.role} recruiters look for it.")]
    return asks


def _tools(text):
    """Known tools in the order the line names them."""
    found = sorted(matcher.find_skills(text), key=lambda skill: matcher.PATTERNS[skill].search(text).start())
    return [skill.lower() if skill in DATA["everyday_skills"] else skill for skill in found]


# How a rewrite ends, with and without numbers, when the kind of line matters more than its topic.
SPECIAL_ENDS = {
    "used": (", with [result, such as time saved or errors found]", " for [who needed it]"),
    "learned": (", which [what it does or who uses it]", " through [course or practice], and used {it} to [task or project]"),
    "joined": (", with [result, such as a finished demo, a prize or good feedback]", " with [who you worked with], and [what came of it]"),
    "together": (", with [result, such as time saved or work finished early]", " by [how you worked, such as weekly calls or a shared plan], so that [what went well]"),
}  # fmt: skip


SAY = {
    "duty": ("Describes a duty, not an outcome", "Your sentence describes your responsibility but does not explain the outcome."),
    "worked": ("Does not show your own part", "The work is described, but your individual contribution is missing."),
    "helped": ("Does not show your own part", "You say you helped, but your individual contribution is missing."),
    "involved": ("Does not show your own part", "You say you were involved, but your individual contribution is missing."),
    "we": ("Says “we”, not what you did", "The work is described, but your individual contribution is missing."),
    "project": ("Describes the project, not your part in it", "The project is described, but your individual contribution is missing."),
    "joined": ("Says you took part, not what you did", "You name the group or event, but your individual contribution is missing."),
    "together": ("Says who you worked with, not what you did", "You name the people, but your individual contribution is missing."),
    "learned": ("Says what you learned, not what you did with it", "Recruiters look for proof that you have used a skill, not only met it."),
    "area": ("Names an area of work, not what you did", "This names a kind of work without saying what you did in it."),
    "tasks": ("Lists tasks without their purpose", "This sentence lists several tasks without explaining what they were for."),
}


def _say(kind, topic, base, text, gaps, about):
    """The problem in a few words, and what a recruiter cannot tell."""
    unknown = ", ".join(gaps[:-1]) + (" or " if len(gaps) > 1 else "") + gaps[-1]
    if kind == "used":
        tools = _tools(text)[:2]
        return f"Names {_list(tools) or 'a tool'}, not what you did with {'them' if len(tools) > 1 else 'it'}", f"The technology is mentioned, but its actual use is unclear. A recruiter cannot tell {unknown}."
    if kind == "short":
        return "Too short to show your work", f"{len(text.split())} words are too few. A recruiter cannot tell {unknown}."
    if kind == "claim":
        words = text if len(text.split()) < 9 else " ".join(text.split()[:8]) + "…"
        return "Claims a benefit without showing it", f"You write “{words}”, but that is hard to believe without a fact. A recruiter cannot tell {unknown}."
    if kind in SAY:
        note, missing = SAY[kind]
        if has_result(text):
            return note, missing + " Start with the action you took, and keep your number."
        return note, f"{missing} A recruiter cannot tell {unknown}."
    note = min(topic["notes"], key=lambda n: about.seen[n])
    about.seen[note] += 1
    did = re.split(r"[,;(]| using | with | through | by | that | which | to (?!the\b|an?\b)", base)[0]
    if 2 < len(did.split()) < 13 and "[" not in did:
        return note, f"You say you {did[0].lower() + did[1:]}, but not {unknown}."
    return note, f"Your work is clear, but a recruiter cannot tell {unknown}."


def _better(base, end):
    """ "Improved website performance" says that something got better, but not what changed or how anyone knows."""
    how = "" if " by " in base else " by [what you changed]"
    return make(
        "Claims an improvement without showing it",
        f"You write “{base}”, but not how you know. A recruiter cannot tell what you changed, or how big the difference was.",
        [
            "What exactly got better: time, cost, errors or quality?",
            "What was it like before, and what is it like now?",
            "What did you change to make that happen?",
            "If you did not measure it, what did you or other people notice?",
        ],
        f"{base}{how}, from [before] to [after]{end}",
        f"{base}{how}, so that [who noticed it] could [what became easier]{end}",
        kind="claim",
    )


def _long(text, base, end, about):
    """Keeps the main part of a long line and offers the rest as a second line."""
    size, cut = len(text.split()), None
    for found in re.finditer(r"[.;,]\s+(?:(?:and|then|also|while)\s+)*|\s+(?:and|which|while)\s+(?:also\s+)?", base):
        if 8 <= len(base[: found.start()].split()) <= 26:
            cut = found
    rest = _also_past(" ".join(_action(base[cut.end() :].strip())).strip()) if cut else ""
    asks = [f"Could this be a line of its own? “{rest[:1].upper()}{rest[1:]}”"] if rest else ["Which part is the main point? Keep that, and move the rest to a second line."]
    asks += [f"Which fact matters most for a {about.role or 'new'} job? Put it first.", "Which words could any candidate write? Cut those."]
    if not has_result(base[: cut.start()] if cut else base):
        asks.append("Is there one result or number to keep in the first line?")
    return make(
        f"Too long to read quickly ({size} words)",
        f"The main point gets lost in {size} words. Recruiters skim, so one action, one tool and one result are enough for a line.",
        asks,
        (base[: cut.start()] if cut else "[Action] [what you built or did] using [tool], with [main result]") + end,
        kind="long",
    )


# --- Notes for filler words in the summary and the skills ---


def summary_note(filler: str, about: About) -> dict:
    role, tools = about.role or "[role you want]", _list(about.listed[:3])
    return make(
        f"“{filler}” could describe anyone",
        "It does not tell a recruiter what you can do. A summary works when it names the role you want, your main tools and your best piece of work.",
        [
            "What are you now: a student, a new graduate, or someone with some months of work?",
            f"You list {tools}. Which two of them do you know best?" if about.listed else "Which two tools do you know best?",
            f"Which work are you proudest of? You could use: “{about.proof}”" if about.proof else "Which project or job are you proudest of, and what came of it?",
            f"What draws you to {role} work? Give a real reason, or leave it out.",
        ],
        f"[What you are now, such as final-year student] looking for a {role} role, with {tools or '[your two strongest tools]'}. "
        + (about.proof or "[Your best work and what came of it].").rstrip(".") + ".",
        kind="filler",
    )  # fmt: skip


def skills_note(text: str, fillers: list[str], about: About) -> dict:
    lower = {f.lower() for f in fillers}
    kept = [p.strip() for p in re.split(r"[,;|]", text) if p.strip() and not any(f in p.lower() for f in lower)]
    office = lower == {"ms office"}
    unlisted = [s for s in about.shown if s not in about.listed]
    wanted = matcher.role_skills(about.role, about.listed + about.shown)[1][:3] if about.role in matcher.ROLES else []
    asks = [f"You mention {_list(unlisted[:3])} in your work lines. Should this list have {'them' if len(unlisted) > 1 else 'it'} too?"] if unlisted else []
    asks += ["Which Office programs do you know well, such as Excel or PowerPoint? Name those."] if office else [
        f"Where did you show “{fillers[0].lower()}”? Put that in a work line: what you did, and with whom."
    ]  # fmt: skip
    asks += ["Which of these tools could you use in a test tomorrow? List those first."]
    asks += [f"{about.role} jobs often ask for {_list(wanted)}. Do you know any of them?"] if wanted else []
    return make(
        f"“{fillers[0]}” is {'too general' if office else 'not a skill you can show'}",
        "Recruiters use this list to check for tools and methods. "
        + ("Name the exact programs instead." if office else f"They cannot check {_list([f'“{f.lower()}”' for f in dict.fromkeys(fillers)])}."),
        asks,
        ", ".join(kept) or "[tools and methods you can show]",
        kind="filler",
    )


def _list(items) -> str:
    items = list(items)
    return ", ".join(items[:-1]) + (" and " if len(items) > 1 else "") + items[-1] if items else ""
