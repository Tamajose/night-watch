"""Compiler from the desk's spoken English rules to exact rules.

Pipeline for one rule text:
  1. normalise quotes, protect quoted values (case and spelling kept);
  2. read the outcome (decision, reason, freeze, stop) and cut it out;
  3. what is left is the condition: protect parentheses, value lists, kind
     lists and comparison phrases, then split it into a tree using the desk's
     grouping words (both/either/all of these/any one of these/not);
  4. turn every leaf phrase into {fact, op, value} with the keyword table.

The desk follows fixed conventions (Rule Language §1.7), which is what makes a
deterministic parser possible. A phrase that names nothing in the keyword table
compiles to an undefined fact, which reads as missing (Rule Language §1.6.5).
"""
import re

from .features import FEATURES, OUT4


class CompileError(Exception):
    pass


UNKNOWN = "unknown.fact"

# ---------------------------------------------------------------- vocabulary

TYPE_WORDS = [
    (r"mfs\s+cash-?outs?|cash-?outs?|cashouts?", "MFS_CASHOUT"),
    (r"card\s+payments?|card\s+transactions?", "CARD_TXN"),
    (r"bill\s+payments?", "BILL_PAY"),
    (r"incoming\s+remittances?|remittances?", "REMITTANCE_IN"),
    (r"salary\s+credits?", "SALARY_CREDIT"),
    (r"transfers?", "TRANSFER"),
    (r"log-?ins?|logins?", "LOGIN"),
    (r"sim\s+swaps?", "SIM_SWAP"),
    (r"device\s+changes?", "DEVICE_CHANGE"),
    (r"password\s+resets?", "PASSWORD_RESET"),
    (r"beneficiary\s+adds?", "BENEFICIARY_ADD"),
    (r"analyst\s+verdicts?", "ANALYST_VERDICT"),
]
SEGMENT_WORDS = [
    (r"students?", "STUDENT"), (r"salaried", "SALARIED"), (r"business(?:es)?", "BUSINESS"),
    (r"elderly", "ELDERLY"), (r"expat[\s_\-]+famil(?:y|ies)", "EXPAT_FAMILY"),
    (r"general", "GENERAL"),
]
RAIL_WORDS = [(r"npsb", "NPSB"), (r"beftn", "BEFTN"), (r"rtgs", "RTGS"), (r"internal", "INTERNAL")]
ENTRY_WORDS = [(r"online", "ONLINE"), (r"pos|point[\s\-]+of[\s\-]+sale|in[\s\-]+person|in[\s\-]+store", "POS")]
AGE_WORDS = [(r"18\s*(?:-|to)\s*25", "18-25"), (r"26\s*(?:-|to)\s*35", "26-35"),
             (r"36\s*(?:-|to)\s*45", "36-45"), (r"46\s*(?:-|to)\s*59", "46-59"),
             (r"60\s*(?:\+|plus|ormore|or\s+more|or\s+older)", "60+")]
VERDICT_WORDS = [(r"fraud", "FRAUD"), (r"legit(?:imate)?", "LEGIT")]

ENUM_VOCAB = [w for w, _ in TYPE_WORDS + SEGMENT_WORDS + RAIL_WORDS + ENTRY_WORDS + VERDICT_WORDS]
ENUM_RE = r"(?:(?:an?|the)\s+)?(?:" + "|".join(ENUM_VOCAB) + r"|\d+\s*-\s*\d+|\d+\+)"

VAL = (r"(?:the\s+number\s+-?\d+|the\s+string\s+qstr\d+x|qstr\d+x|-?\d+(?:\s*-\s*\d+|\+)?"
       r"|true|false|null|" + ENUM_RE + r")")
VALSEQ = (r"(?:" + VAL + r"(?:\s*,\s*(?:and\s+|or\s+)?" + VAL + r")*"
          r"(?:\s*,?\s*(?:or|and)\s+" + VAL + r")?)")

KIND = (r"(?:(?:an?|the)\s+)?(?:mfs\s+cash-?outs?|cash-?outs?|card\s+payments?|bill\s+payments?"
        r"|transfers?|log-?ins?|logins?|sim\s+swaps?|device\s+changes?|password\s+resets?)")
KIND_LIST = re.compile(KIND + r"(?:\s*,\s*" + KIND + r")*\s*,?\s*(?:or|and)\s+" + KIND)

REASONS = [
    ("account takeover", "ACCOUNT_TAKEOVER"), ("mule activity", "MULE_ACTIVITY"),
    ("social engineering scam", "SOCIAL_ENGINEERING_SCAM"), ("card testing", "CARD_TESTING"),
    ("dormant reactivation", "DORMANT_REACTIVATION"),
]

# ---------------------------------------------------------------- outcome

DEC_MAP = {"approve": "APPROVE", "approved": "APPROVE", "hold": "HOLD", "held": "HOLD",
           "decline": "DECLINE", "declined": "DECLINE"}

DEC_A = re.compile(
    r"(?:\bthen\s+)?(?:\b(?:you|we)\s+)?(?:\b(?:should|must|will|shall|to)\s+)?"
    r"\b(approve|hold|decline)\s+(?:it|this(?:\s+one)?|that(?:\s+one)?|them|the\s+(?:payment|transaction|"
    r"event|transfer|request|money|cash-?out|txn|bill\s+payment|card\s+payment))\b"
    r"(?:\s+for\s+(?:the\s+|an\s+)?analysts?(?:\s+to\s+(?:review|check|look\s+at|decide))?)?")
DEC_B = re.compile(
    r"(?:\b(?:it|this|that|the\s+(?:payment|transaction|event|transfer))\s+)?"
    r"\b(?:should|must|will|shall|is\s+to|has\s+to|needs\s+to|gets?|is|are)\s+(?:be\s+|get\s+)?"
    r"(approved|held|declined)\b"
    r"(?:\s+for\s+(?:the\s+)?analysts?(?:\s+to\s+(?:review|check|decide))?)?")
DEC_C = re.compile(r"\b(approve|hold|decline|approved|held|declined)\b(?!\s*:)")

REASON_RE = re.compile(
    r"(?:\b(?:as|for|with\s+the\s+reason|with\s+reason|reason|citing|under|labell?ed|marked|"
    r"classed|treated\s+as|as\s+being)\s+)?(?:(?:an?|the|suspected|likely|possible|a\s+case\s+of)\s+)*"
    r"\b(account\s+takeover|mule\s+activity|social\s+engineering\s+scam|card\s+testing|"
    r"dormant\s+reactivation)\b(?:\s+case)?")
NONE_RE = re.compile(r"(?:\b(?:and\s+)?with\s+)?\bno\s+fraud\s+reason\b(?:\s+given|\s+attached)?")
FREEZE_RE = re.compile(
    r"(?:\b(?:and|then|also)\s+)*\bfreez(?:e|es|ing)\s+(?:the\s+|their\s+|this\s+|that\s+|its\s+|his\s+|her\s+)?"
    r"(?:customer'?s\s+)?(?:own\s+|source\s+|sending\s+)?account\b(?:\s+too|\s+as\s+well)?"
    r"|(?:\b(?:and|then)\s+)?(?:\bthe\s+)?\baccount\s+(?:should\s+be\s+|must\s+be\s+|is\s+|gets\s+|will\s+be\s+)?frozen\b")
STOP_RE = re.compile(
    r"(?:\b(?:and|then|so)\s+)*(?:\bdon'?t|\bdo\s+not|\bnever|\bwithout)\s+(?:go(?:ing)?\s+on\s+to\s+)?"
    r"check(?:ing)?\s+any\s+(?:further|more|other|later|remaining)\s+rules?\b"
    r"|\bno\s+further\s+rules?\s+(?:are|is|should\s+be|get|gets)\s+checked\b"
    r"|\bcheck\s+no\s+further\s+rules?\b")
CONT_RE = re.compile(
    r"(?:\b(?:and|then|so)\s+)*\b(?:keep|continue|carry\s+on|go\s+on)\s+(?:checking|to\s+check|evaluating)\s+"
    r"(?:the\s+rest|the\s+remaining\s+rules|the\s+other\s+rules|further\s+rules|the\s+later\s+rules)"
    r"(?:\s+of\s+the\s+rules)?\b|\bkeep\s+checking\b")
ONCE_RE = re.compile(
    r"\b(?:once|after|when|if|as\s+soon\s+as)\s+(?:that|this|it|the\s+rule|this\s+rule)\s+"
    r"(?:has\s+)?match(?:es|ed)?\b\s*,?|\bin\s+that\s+case\b\s*,?|\bwhen\s+it\s+does\b\s*,?")

CUT = " § "

FRAME_RE = re.compile(
    r"\b(?:the\s+)?(?:answer|right\s+call|correct\s+call|outcome|decision|verdict|action|response|rule|instruction)\s+"
    r"(?:here\s+)?(?:is\s+(?:simple|this|as\s+follows|clear)\b|(?:is|should\s+be|must\s+be|will\s+be)(?:\s+to\b)?|to\s+take\b)"
    r"|\b(?:your|our)\s+(?=§)"
    r"|\b(?:we|i|the\s+desk)\s+(?:want|need|expect|ask)s?\s+(?:you\s+)?(?:to\b)?"
    r"|\b(?:you\s+)?(?:should|must)\s+(?=§)"
    r"|\bmake\s+sure\s+(?:that\s+)?(?:you\b)?|\bbe\s+sure\s+to\b"
    r"|\b(?:if|when|whenever)\s+(?:they\s+do|so|that\s+happens|that\s+is\s+(?:the\s+case|so)|you\s+see\s+(?:it|this|that)|both\s+do)\b"
    r"|\bdo\s+(?:that|this|so)\b|\btreat\s+(?:it|this|that)\b|\b(?:this|that|the)\s+(?:rule\s+)?applies\b"
    r"|\bwatch\s+(?:out\s+)?for\s+this\b|\bhere\s+is\s+(?:one|a\s+rule)\b(?:\s+for\s+[a-z ]{0,30}?(?:patterns?|cases?))?"
    r"|\bwith\s+the\s+account\s+left\s+(?:alone|open|as\s+it\s+is)\b")


def _norm_text(text):
    t = text.replace("’", "'").replace("‘", "'").replace("“", '"')
    t = t.replace("”", '"').replace(" ", " ").replace("–", "-").replace("—", " - ")
    return t


def _protect_quotes(text, store):
    def repl(m):
        store.append(m.group(1))
        return f" qstr{len(store) - 1}x "
    return re.sub(r'"([^"]*)"', repl, text)


def read_outcome(t):
    """Returns (decision, reason, freeze, stop, text_without_outcome)."""
    decision = None
    for rx in (DEC_A, DEC_B):
        m = rx.search(t)
        if m:
            decision = DEC_MAP[m.group(1)]
            t = t[:m.start()] + CUT + t[m.end():]
            break
    if decision is None:
        ms = list(DEC_C.finditer(t))
        if not ms:
            raise CompileError("no decision")
        m = ms[-1]
        decision = DEC_MAP[m.group(1)]
        t = t[:m.start()] + CUT + t[m.end():]

    reason = "NONE"
    m = REASON_RE.search(t)
    if m:
        words = re.sub(r"\s+", " ", m.group(1))
        reason = dict(REASONS)[words]
        t = t[:m.start()] + CUT + t[m.end():]
    else:
        m = NONE_RE.search(t)
        if m:
            t = t[:m.start()] + CUT + t[m.end():]

    freeze = False
    m = FREEZE_RE.search(t)
    if m:
        freeze = True
        t = t[:m.start()] + CUT + t[m.end():]

    stop = False
    m = STOP_RE.search(t)
    if m:
        stop = True
        t = t[:m.start()] + CUT + t[m.end():]
    else:
        m = CONT_RE.search(t)
        if m:
            t = t[:m.start()] + CUT + t[m.end():]

    t = ONCE_RE.sub(CUT, t)
    t = FRAME_RE.sub(CUT, t)
    return decision, reason, freeze, stop, t


LEAD_RE = re.compile(
    r"^(?:[\s,;.:?!\-]|\band\b|\bthen\b|\bso\b|\balso\b|\bsuppose\b|\bsupposing\b|\bassume\b)*"
    r"(?:(?:if|when|whenever|where|in\s+case|provided\s+that|as\s+long\s+as|only\s+if|for\s+any\s+event\s+where"
    r"|for\s+events?\s+where|in\s+the\s+case\s+that|should)\b\s*)?")
TRAIL_RE = re.compile(r"(?:[\s,;.:?!\-]|\bthen\b|\band\b|\bso\b|\bit\b)*$")


def condition_text(t):
    chunks = [c for c in t.split(CUT.strip())]
    best = ""
    for c in chunks:
        c2 = TRAIL_RE.sub("", LEAD_RE.sub("", c.strip()))
        if len(re.findall(r"[a-z0-9]+", c2)) > len(re.findall(r"[a-z0-9]+", best)):
            best = c2
    return best.strip()


# ---------------------------------------------------------------- condition protection

class Ctx:
    def __init__(self, quotes):
        self.quotes = quotes
        self.parens = []
        self.vlists = []   # (kind, raw text)
        self.klists = []


def _prepare(s, ctx):
    s = re.sub(r"\(?\s*(?:with\s+)?both\s+ends\s+(?:of\s+(?:the|that)\s+(?:window|range)\s+)?(?:are\s+)?"
               r"(?:included|inclusive|counted)\s*\)?", " ", s)
    s = re.sub(r"\bon\s+top\s+of\s+(?:both\s+of\s+)?(?:those|that|these|them|this|all\s+that)\s*,?", " ", s)
    s = re.sub(r"\bin\s+addition\s+to\s+(?:both\s+of\s+)?(?:those|that|these|them)\s*,?", " ", s)
    s = re.sub(r"\bboth\s+of\s+(?:those|these|them)\b", " ", s)
    s = re.sub(r"\bin\s+addition\b\s*,?", " ", s)

    # protect parentheses (content kept for describing facts)
    def prepl(m):
        ctx.parens.append(m.group(1))
        return f" plst{len(ctx.parens) - 1}x "
    for _ in range(3):
        s = re.sub(r"\(([^()]*)\)", prepl, s)

    # comparison phrases containing "or"
    s = re.sub(r"\bmissing\s+or\s+null\b", " missingornull ", s)
    s = re.sub(r"\bnull\s+or\s+missing\b", " missingornull ", s)
    s = re.sub(r"\bor\s+(?:more|greater|higher|above|over|older|longer|later)\b", " ormore ", s)
    s = re.sub(r"\bor\s+(?:less|fewer|lower|below|under|younger|shorter|earlier)\b", " orless ", s)

    # empty groups / lists
    s = re.sub(r"\ball\s+of\s+an\s+empty\s+list\s+of\s+conditions(?:\s+(?:are|is)\s+(?:met|true|satisfied))?"
               r"(?:\s*,?\s*which\s+is\s+always\s+true)?", " alwaystrue ", s)
    s = re.sub(r"\b(?:any|one|at\s+least\s+one)\s+(?:one\s+)?of\s+an\s+empty\s+list\s+of\s+conditions"
               r"(?:\s+(?:are|is)\s+(?:met|true|satisfied))?(?:\s*,?\s*which\s+is\s+never\s+true)?",
               " nevertrue ", s)
    s = re.sub(r"\bcontains?\s+any\s+of\s+an\s+empty\s+list(?:\s+of\s+[a-z]+)?(?:\s*,?\s*ignoring\s+case)?"
               r"(?:\s*,?\s*which\s+is\s+never\s+true)?", " containsempty ", s)
    s = re.sub(r"\b(?:is\s+)?none\s+of\s+an\s+empty\s+list(?:\s+of\s+[a-z]+)?(?:\s*,?\s*which\s+is\s+always\s+true)?",
               " emptynotin ", s)
    s = re.sub(r"\b(?:is\s+)?(?:any\s+)?one\s+of\s+an\s+empty\s+list(?:\s+of\s+[a-z]+)?"
               r"(?:\s*,?\s*which\s+is\s+never\s+true)?", " emptyin ", s)

    def vrepl(kind):
        def r(m):
            ctx.vlists.append((kind, m.group(1)))
            return f" {kind} vlst{len(ctx.vlists) - 1}x "
        return r
    s = re.sub(r"\bcontains?\s+any\s+of\s+(?:these|the\s+following)?(?:\s+(?:words|strings|phrases|texts|values))?"
               r"\s*,?\s*(?:(?:while\s+|when\s+)?ignoring\s+(?:the\s+)?case|case-insensitively|regardless\s+of\s+case)?"
               r"\s*:?\s*(" + VALSEQ + r")(?:\s*,?\s*(?:ignoring\s+(?:the\s+)?case|case-insensitively))?",
               vrepl("containsany"), s)
    s = re.sub(r"\b(?:is\s+)?none\s+of(?:\s+(?:these|the\s+following|the\s+values))?\s*:?\s*(" + VALSEQ + r")",
               vrepl("notin"), s)
    s = re.sub(r"\b(?:is\s+)?(?:any\s+)?one\s+of(?:\s+(?:these|the\s+following|the\s+values))?\s*:?\s*(" + VALSEQ + r")",
               vrepl("isin"), s)

    s = re.sub(r"\b((?:in|during|over|within)\s+(?:the\s+)?(?:last\s+|past\s+|previous\s+|preceding\s+|prior\s+)?"
               r"\d+\s+minutes?\s+(?:before|preceding|prior\s+to|leading\s+up\s+to|up\s+to|after)\s+"
               r"(?:this|the\s+current)\s+(?:event|one|payment|transfer|transaction|card\s+payment|cash-?out))\s*,", r"\1 ", s)

    s = re.sub(r",?\s*(?:\bnot\s+(?:counting|including)\s+(?:this|the\s+current)\s+"
               r"(?:one|event|payment|transfer|transaction)"
               r"|\bexcluding\s+(?:this|the\s+current)\s+(?:one|event|payment|transfer|transaction)"
               r"|\b(?:this|the\s+current)\s+(?:one|event|payment|transfer|transaction)\s+"
               r"(?:excluded|does\s+not\s+count|is\s+not\s+counted|not\s+counted|is\s+not\s+included|not\s+included)"
               r"|\bwithout\s+(?:this|the\s+current)\s+(?:one|event))\s*,?", " ", s)

    s = re.sub(r",?\s*\b((?:this|the\s+current)\s+one\s+"
               r"(?:(?:included|counted|counts)(?:\s+(?:too|as\s+well))?|too|as\s+well)|"
               r"includ(?:ing|es)\s+(?:this|the\s+current)\s+(?:one|event|payment|transfer|transaction)|"
               r"count(?:ing|s)?\s+(?:this|the\s+current)\s+(?:one|event|payment|transfer|transaction)|"
               r"(?:as\s+well\s+as|plus|along\s+with|together\s+with)\s+(?:this|the\s+current)\s+one)\s*,?",
               lambda m: " " + m.group(1) + " ", s)
    s = re.sub(r"\b(or|and)\s+(?=(?:made|sent|logged|cashed|paid|transferred|did|used|received)\b)",
               lambda m: "_" + m.group(1) + "_ ", s)

    def krepl(m):
        ctx.klists.append(m.group(0))
        return f" klst{len(ctx.klists) - 1}x "
    s = KIND_LIST.sub(krepl, s)
    s = re.sub(r"[.?!](?=\s|$)", " ; ", s)
    return s


def _tokens(s):
    return re.findall(r"[a-z0-9_+\-'%]+|[,;:]", s)


def _expand(text, ctx):
    """Text of a leaf with parentheses and kind lists put back (for describing)."""
    for _ in range(3):
        text = re.sub(r"plst(\d+)x", lambda m: " " + ctx.parens[int(m.group(1))] + " ", text)
    text = re.sub(r"klst(\d+)x", lambda m: " " + ctx.klists[int(m.group(1))] + " ", text)
    return re.sub(r"\s+", " ", text).strip()


# ---------------------------------------------------------------- structure

NOT_PHRASES = [
    ["it", "is", "not", "the", "case", "that"], ["it's", "not", "the", "case", "that"],
    ["it", "is", "not", "true", "that"], ["it's", "not", "true", "that"],
    ["not", "the", "case", "that"], ["it", "isn't", "the", "case", "that"],
]
FILLER_START = {"and", "or", "that", ",", ";", ":", "then", "also", "so", "while", "with"}


def _strip(toks):
    while toks and toks[0] in FILLER_START:
        toks = toks[1:]
    while toks and toks[-1] in {"and", "or", ",", ";", ":", "then", "so"}:
        toks = toks[:-1]
    return toks


def _split(toks):
    """Split at top-level connectors. Returns (items, kind)."""
    items, cur, stack, kinds = [], [], [], set()
    i = 0
    while i < len(toks):
        w = toks[i]
        if w == "both" and not (i + 1 < len(toks) and toks[i + 1] in ("ends",)):
            stack.append("and")
            cur.append(w)
        elif w == "either":
            stack.append("or")
            cur.append(w)
        elif w in ("and", "or") and stack and stack[-1] == w:
            stack.pop()
            cur.append(w)
        elif not stack and w in (",", ";", "and", "or"):
            if w in ("and", "or"):
                kinds.add(w)
            if cur:
                items.append(cur)
            cur = []
        else:
            cur.append(w)
        i += 1
    if cur:
        items.append(cur)
    kind = "any" if "or" in kinds else "all"
    return [it for it in (_strip(x) for x in items) if it], kind


INTRO_ANY = re.compile(r"\b(any|at\s+least\s+one|one\s+or\s+more|either)\b")


def parse_cond(toks, ctx):
    toks = _strip(toks)
    if not toks:
        return {"all": []}
    # group introduced by a colon: "three things come together: A, B, and C"
    if ":" in toks:
        k = toks.index(":")
        intro = " ".join(toks[:k])
        if re.search(r"\b(things?|these|following|conditions?|all|any|both|together|true|hold|met)\b", intro) \
                and len(toks[:k]) <= 12:
            body = toks[k + 1:]
            items, _ = _split(body)
            kind = "any" if INTRO_ANY.search(intro) else "all"
            neg = re.search(r"\bnot\s+the\s+case\b|\bnone\s+of\b", intro)
            node = {kind: _children(items, ctx)}
            return {"not": node} if neg else node
        # otherwise the colon only introduces a sentence
        parts = [x for x in (_strip(toks[:k]), _strip(toks[k + 1:])) if x and not _is_filler(x)]
        if not parts:
            return {"all": []}
        if len(parts) == 1:
            return parse_cond(parts[0], ctx)
        return {"all": [parse_cond(x, ctx) for x in parts]}
    items, kind = _split(toks)
    items = [x for x in items if not _is_filler(x)]
    if not items:
        return {"all": []}
    if len(items) == 1:
        return parse_item(items[0], ctx)
    return {kind: [parse_item(it, ctx) for it in items]}


FILLER_WORDS = set((
    "a an the this that these those it its is are be to of for on in if when whenever then so and or also "
    "answer call outcome decision rule right correct simple suppose should must you we they do does here "
    "one two three four condition conditions thing things both all any hold holds true met following "
    "come comes together apply applies case watch see make sure your our there check checks look looks "
    "happens happen at once as follows is: mule fraud pattern patterns payment transaction event"
).split())


def _is_filler(toks):
    return all(t in FILLER_WORDS or t in (",", ";", ":") for t in toks)


def _children(items, ctx):
    return [parse_item(it, ctx) for it in items if not _is_filler(it)]


def parse_item(toks, ctx):
    toks = _strip(toks)
    for ph in NOT_PHRASES:
        if toks[:len(ph)] == ph:
            return {"not": parse_cond(toks[len(ph):], ctx)}
    if toks and toks[0] == "both":
        items, _ = _split(_strip(toks[1:]))
        if len(items) == 1:
            return parse_item(items[0], ctx)
        return {"all": [parse_item(it, ctx) for it in items]}
    if toks and toks[0] == "either":
        items, _ = _split(_strip(toks[1:]))
        if len(items) == 1:
            return parse_item(items[0], ctx)
        return {"any": [parse_item(it, ctx) for it in items]}
    if ":" in toks:
        return parse_cond(toks, ctx)
    return parse_leaf(" ".join(toks).replace(" ,", ","), ctx)


# ---------------------------------------------------------------- leaves

def _value(raw, ctx):
    """Parse one value token sequence into a JSON value. Returns (ok, value)."""
    raw = raw.strip()
    m = re.fullmatch(r"the\s+string\s+qstr(\d+)x", raw)
    if m:
        return True, ctx.quotes[int(m.group(1))]
    m = re.fullmatch(r"qstr(\d+)x", raw)
    if m:
        return True, ctx.quotes[int(m.group(1))]
    m = re.fullmatch(r"(?:the\s+number\s+)?(-?\d+)", raw)
    if m:
        return True, int(m.group(1))
    if raw in ("true", "false"):
        return True, raw == "true"
    if raw == "null":
        return True, None
    return False, raw


def _list_values(raw, ctx):
    parts = re.split(r"\s*,\s*(?:and\s+|or\s+)?|\s+(?:or|and)\s+", raw.strip())
    return [p for p in (x.strip() for x in parts) if p]


NUMV = r"(?:the\s+number\s+)?(-?\d+)|the\s+string\s+qstr(\d+)x"
UNIT = r"((?:\s+(?!and\b|or\b|is\b|was\b)[a-z%'\-]+){0,3}?)"


def _numv(m, ctx, g=1):
    if m.group(g) is not None:
        return int(m.group(g))
    return ctx.quotes[int(m.group(g + 1))]


def extract_op(text, ctx):
    """Find the comparison in a leaf. Returns (op, value, raw_value_word, remaining_text)."""
    m = re.search(r"\b(?:is|are|was|be)?\s*missingornull\b|\b(?:is|are|was)\s+(?:missing|absent|null)\b", text)
    if m:
        return "is_missing", None, None, text[:m.start()] + " " + text[m.end():]
    m = re.search(r"\bcontainsempty\b", text)
    if m:
        return "contains_any", [], None, text[:m.start()] + " " + text[m.end():]
    m = re.search(r"\bemptyin\b", text)
    if m:
        return "in", [], None, text[:m.start()] + " " + text[m.end():]
    m = re.search(r"\bemptynotin\b", text)
    if m:
        return "not_in", [], None, text[:m.start()] + " " + text[m.end():]
    m = re.search(r"\b(containsany|notin|isin)\s+vlst(\d+)x", text)
    if m:
        kind = {"containsany": "contains_any", "notin": "not_in", "isin": "in"}[m.group(1)]
        raw = ctx.vlists[int(m.group(2))][1]
        words = _list_values(raw, ctx)
        rest = text[:m.start()] + " " + text[m.end():]
        return kind, words, None, rest
    m = re.search(r"\b(?:is\s+not\s+equal\s+to|is\s+something\s+other\s+than|is\s+anything\s+other\s+than"
                  r"|does\s+not\s+equal|doesn't\s+equal|is\s+other\s+than|isn't\s+equal\s+to|is\s+not|isn't)\s+"
                  r"(" + VAL + r")", text)
    if m:
        return "neq", None, m.group(1), text[:m.start()] + " " + text[m.end():]
    m = re.search(r"\b(\d+)\s*(?:percent|per\s+cent|%)\b[^,;]*?\s+(ormore|orless)\b", text)
    if m:
        op = "gte" if m.group(2) == "ormore" else "lte"
        return op, int(m.group(1)), None, text[:m.start(2)] + " " + text[m.end(2):]
    pats = [
        ("gte", r"\b(?:is\s+|are\s+|was\s+)?at\s+least\s+(?:" + NUMV + r")"),
        ("lte", r"\b(?:is\s+|are\s+|was\s+)?(?:no\s+more\s+than|not\s+more\s+than|at\s+most)\s+(?:" + NUMV + r")"),
        ("gte", r"(?:" + NUMV + r")" + UNIT + r"\s+ormore\b"),
        ("lte", r"(?:" + NUMV + r")" + UNIT + r"\s+orless\b"),
        ("gt", r"\b(?:is\s+|are\s+|was\s+)?(?:more|greater|higher|larger|longer|bigger)\s+than\s+(?:" + NUMV + r")"),
        ("lt", r"\b(?:is\s+|are\s+|was\s+)?(?:less|fewer|lower|smaller|shorter)\s+than\s+(?:" + NUMV + r")"),
    ]
    for op, p in pats:
        m = re.search(p, text)
        if m:
            unit = ""
            if m.re.groups >= 3 and m.group(3):
                unit = m.group(3)
            return op, _numv(m, ctx), None, text[:m.start()] + " " + unit + " " + text[m.end():]
    m = re.search(r"\b(?:made|done|happened|located|based|sent|carried\s+out)\s+(?:in|from|at)\s+(qstr\d+x)", text)
    if m:
        ok, v = _value(m.group(1), ctx)
        return "eq", v, None, text[:m.start()] + " " + m.group(0) + " " + text[m.end():]
    m = re.search(r"\b(?:is\s+equal\s+to|equals?|is\s+exactly|equal\s+to|is|are|was|were|be|of)\s+"
                  r"(the\s+number\s+-?\d+|the\s+string\s+qstr\d+x|qstr\d+x|true|false|null|-?\d+(?!\s*-\s*\d)(?!\+)"
                  r"(?!\s+(?:minutes|days|hours)\s+(?:before|ago)))\b", text)
    if m:
        ok, v = _value(m.group(1), ctx)
        return "eq", v, None, text[:m.start()] + " is " + text[m.end():]
    m = re.search(r"\b(?:by|via|using|through|with|sells?|selling|called|named|to|at)?\s*(qstr\d+x)", text)
    if m:
        ok, v = _value(m.group(1), ctx)
        word = re.match(r"\s*(by|via|using|through|with|sells?|selling|called|named|to|at)\b", m.group(0))
        keep = (" " + word.group(1) + " ") if word else " "
        return "eq", v, None, text[:m.start()] + keep + text[m.end():]
    return None, None, None, text


def _map_enum(word, table):
    w = word.strip()
    w = re.sub(r"^(?:an?|the)\s+", "", w)
    for rx, val in table:
        if re.fullmatch(rx, w):
            return val
    return None


ENUM_FACTS = {
    "event.rail": RAIL_WORDS, "event.customer.segment": SEGMENT_WORDS,
    "event.customer.age_band": AGE_WORDS, "event.entry_mode": ENTRY_WORDS,
    "event.type": TYPE_WORDS, "event.verdict": VERDICT_WORDS,
}


def _resolve_word(word, fact, ctx):
    ok, v = _value(word, ctx)
    if ok:
        return v
    table = ENUM_FACTS.get(fact)
    if table:
        mv = _map_enum(word, table)
        if mv is not None:
            return mv
    for t in ENUM_FACTS.values():
        mv = _map_enum(word, t)
        if mv is not None:
            return mv
    return word.upper()


def _kinds(desc):
    k = set()
    if re.search(r"outgoing\s+payments?|payments?\s+(?:going\s+)?out\b|money\s+going\s+out", desc):
        k |= OUT4
    if re.search(r"cash-?outs?|cashouts?", desc):
        k.add("MFS_CASHOUT")
    if re.search(r"card\s+(?:payments?|transactions?|charges?|purchases?|txns?|spends?)|card\s+was\s+used|"
                 r"used\s+(?:the|this|that)\s+(?:same\s+)?card|charges?\s+on\s+(?:the|this|that)", desc):
        k.add("CARD_TXN")
    if re.search(r"bill\s+payments?|\bbills?\b|paid\s+bills?", desc):
        k.add("BILL_PAY")
    if re.search(r"\btransfers?\b|\btransferred\b", desc):
        k.add("TRANSFER")
    if re.search(r"log(?:-|\s)?ins?\b|logged\s+in|\blogins?\b|sign(?:ed)?\s+in|log\s+in", desc):
        k.add("LOGIN")
    if re.search(r"\bsim\b", desc):
        k.add("SIM_SWAP")
    if re.search(r"device\s+changes?|changed\s+(?:\w+\s+){0,2}devices?|switched\s+(?:\w+\s+){0,3}devices?|"
                 r"moved\s+(?:\w+\s+){0,4}(?:new\s+)?device|new\s+device|device\s+was\s+changed", desc):
        k.add("DEVICE_CHANGE")
    if re.search(r"password", desc):
        k.add("PASSWORD_RESET")
    if re.search(r"beneficiar", desc):
        k.add("BENEFICIARY_ADD")
    return k


def _keys(desc):
    keys = set()
    if re.search(r"\b(?:same|this|that|the)\s+card\b(?!\s+(?:payments?|transactions?))", desc):
        keys.add("card_id")
    if re.search(r"\b(?:same|this|that|the)\s+device\b|\bdevice\b(?!\s+changes?)", desc):
        keys.add("device_id")
    if re.search(r"\b(?:same|this|that|the)\s+payee|\bpayee'?s?\s+account|receiving\s+account|"
                 r"\bto\s+(?:this|that|the\s+same)\s+(?:payee|account)|\bthis\s+payee", desc):
        keys.add("counterparty.account_id")
    if re.search(r"\b(?:same|this|that|the|their|its|the\s+customer's)\s+account\b|\bfrom\s+the\s+account", desc):
        keys.add("account_id")
    if re.search(r"\bcustomer\b|\bthey\b|\btheir\b|\bthem\b|\bperson\b", desc):
        keys.add("customer.id")
    return keys


def _window(desc):
    m = re.search(r"(\d+)\s+minutes?\s+(?:before|preceding|prior|leading\s+up|up\s+to)", desc)
    if not m:
        m = re.search(r"(?:last|past|previous|preceding|prior)\s+(\d+)\s+minutes?", desc)
    return int(m.group(1)) if m else None


INC_RE = re.compile(
    r"includ\w*\s+(?:this|the\s+current|the\s+present)\b|(?:this|the\s+current)\s+(?:one|event|payment|transfer|"
    r"cash-?out|card\s+payment|transaction)\s+(?:also\s+)?(?:included|counts|counted|itself)|"
    r"count\w*\s+(?:this|the\s+current)\s+(?:one|event|payment|transfer|transaction)|"
    r"(?:as\s+well\s+as|plus|along\s+with|together\s+with|and\s+also)\s+(?:this|the\s+current)\s+one|"
    r"\bthis\s+one\s+(?:too|included|as\s+well)\b")


def _agg(desc):
    if re.search(r"minutes?\s+(?:since|ago|have\s+passed|had\s+passed|passed|elapsed|went\s+by)|"
                 r"how\s+long\s+ago|\bsince\s+(?:the|their|this|its|a|an|they|it)\b|"
                 r"minutes?\s+(?:after|from)\s+(?:the\s+)?(?:latest|last|most\s+recent)", desc) \
            and not re.search(r"\b(?:number\s+of|how\s+many|total|sum|largest|biggest|different|distinct)\b", desc):
        return "since"
    if re.search(r"\b(?:memo|note|method|way)\b", desc) and \
            re.search(r"\b(?:latest|last|most\s+recent|previous|prior|earlier|preceding)\b", desc):
        return "last"
    if re.search(r"password", desc) and re.search(r"\b(?:by|via|using|through|with|method|how)\b", desc) and \
            re.search(r"\b(?:latest|last|most\s+recent|previous|prior|earlier)\b", desc) and \
            not re.search(r"minutes?|\bnumber\b|how\s+many", desc):
        return "last"
    if re.search(r"\bnew\s+device\b|\bdevice\s+(?:they|the\s+customer|it)\s+(?:moved|switched|changed)\s+to\b", desc) and \
            re.search(r"\b(?:latest|last|most\s+recent|previous|prior|earlier)\b", desc) and \
            not re.search(r"\b(?:number|how\s+many|count)\b", desc):
        return "last"
    if re.search(r"\b(?:different|distinct|unique|separate)\b", desc):
        return "distinct"
    if re.search(r"\b(?:total|sum|summed|add(?:s|ed)?\s+up|combined|altogether|in\s+all|amounts?\s+together)\b", desc):
        return "sum"
    if re.search(r"\b(?:largest|biggest|highest|maximum|max|greatest)\b|\bmost\b(?!\s+recent)", desc):
        return "max"
    if re.search(r"\bnumber\s+of\b|\bhow\s+many\b|\btimes\b|\bcount\b", desc):
        return "count"
    return None


def _filter(desc, kinds):
    if "LOGIN" in kinds:
        if re.search(r"fail|unsuccessful|did\s+not\s+succeed|didn't\s+succeed|did\s+not\s+work|didn't\s+work|wrong", desc):
            return "failed"
        if re.search(r"\bsuccess|\bsucceed|\bworked\b|\bgood\b", desc):
            return "succeeded"
    if re.search(r"never\s+(?:been\s+)?paid|new\s+payees?|first[\s\-]+time|not\s+paid\s+before|hadn't\s+paid|"
                 r"had\s+never|never\s+sent|never\s+transferred|unknown\s+payees?|first\s+seen\s+is\s+missing", desc):
        return "new_payee"
    return None


def match_feature(desc, pre_filter):
    agg = _agg(desc)
    kinds = _kinds(desc)
    window = _window(desc)
    if agg is None and kinds and window is not None:
        agg = "count"
    if agg is None:
        return None
    filt = pre_filter or _filter(desc, kinds)
    keys = _keys(desc)
    inc = bool(INC_RE.search(desc))

    best, best_score = None, -1
    for name, spec in FEATURES.items():
        if spec["agg"] != agg:
            continue
        if kinds and spec["types"] != kinds:
            continue
        if not kinds:
            continue
        if (spec["filter"] or None) != filt:
            continue
        if window is not None and spec["window"] != window:
            continue
        if window is None and spec["window"] is not None:
            continue
        score = 0
        if spec["key"] in keys:
            score += 3
        if spec["inc"] == inc:
            score += 2
        if score > best_score:
            best, best_score = name, score
    if best is None:
        return UNKNOWN
    return best


def parse_leaf(text, ctx):
    if re.search(r"\balwaystrue\b", text):
        return {"all": []}
    if re.search(r"\bnevertrue\b", text):
        return {"any": []}
    text = _expand(text, ctx)

    # feature filters said as amounts on the counted events
    pre_filter = None
    m = re.search(r"\b(?:of|for|worth|amounting\s+to|each\s+of|with\s+an\s+amount\s+of)\s+"
                  r"(?:at\s+least\s+10000|10000(?:\s+taka)?\s+ormore)(?:\s+taka)?", text)
    if m:
        pre_filter = "big"
        text = text[:m.start()] + " " + text[m.end():]
    else:
        m = re.search(r"\b(?:of|for|worth|amounting\s+to|each\s+of|with\s+an\s+amount\s+of)\s+"
                      r"(?:no\s+more\s+than\s+100|at\s+most\s+100|100(?:\s+taka)?\s+orless)(?:\s+taka)?", text)
        if m:
            pre_filter = "small"
            text = text[:m.start()] + " " + text[m.end():]
    if pre_filter is None:
        if re.search(r"\bsmall\s+card\b", text):
            pre_filter = "small"
        elif re.search(r"\bbig\s+(?:transfers?|payments?)\b|\blarge\s+(?:transfers?|payments?)\b", text):
            pre_filter = "big"

    # age bands said in words
    m = re.search(r"\b(?:aged?|age\s+band\s+(?:is\s+)?|in\s+the\s+age\s+band)\s*(?:of\s+)?"
                  r"(18\s*(?:-|to)\s*25|26\s*(?:-|to)\s*35|36\s*(?:-|to)\s*45|46\s*(?:-|to)\s*59|"
                  r"60\s*(?:\+|plus|ormore|or\s+older|and\s+(?:over|above|up)))", text)
    if m and not re.search(r"\bisin\b|\bnotin\b", text):
        neg = bool(re.search(r"\bnot\s+aged\b|\bisn't\s+aged\b", text))
        return {"fact": "event.customer.age_band", "op": "neq" if neg else "eq",
                "value": _map_enum(m.group(1), AGE_WORDS)}
    m = re.search(r"\b(?:in\s+)?(?:the\s+)?"
                  r"(18\s*(?:-|to)\s*25|26\s*(?:-|to)\s*35|36\s*(?:-|to)\s*45|46\s*(?:-|to)\s*59|"
                  r"60\s*(?:\+|plus|ormore|or\s+older|and\s+(?:over|above|up)))\s+age\s+band\b", text)
    if m and not re.search(r"\bisin\b|\bnotin\b", text):
        return {"fact": "event.customer.age_band", "op": "eq",
                "value": _map_enum(m.group(1), AGE_WORDS)}

    op, value, raw_word, desc = extract_op(text, ctx)
    desc = re.sub(r"\s+", " ", desc).strip()
    fact, op, value = identify(desc, op, value, raw_word, pre_filter, ctx, text)
    if op in ("in", "not_in", "contains_any") and isinstance(value, list):
        value = [(_resolve_word(w, fact, ctx) if not isinstance(w, (int, bool)) else w) for w in value] \
            if op != "contains_any" else [(_value(w, ctx)[1] if _value(w, ctx)[0] else w) for w in value]
    if op in ("eq", "neq") and raw_word is not None:
        value = _resolve_word(raw_word, fact, ctx)
    return {"fact": fact, "op": op, "value": value}


SIMPLE = [
    # (fact, regex on description)
    ("counterparty.mins_since_beneficiary_add", r"beneficiar|added\s+(?:\w+\s+){0,4}(?:as\s+a\s+)?(?:saved\s+)?payee|saved\s+(?:\w+\s+){0,3}payee"),
    ("counterparty.first_seen_days", r"days?\b.*\bfirst\s+(?:paid|sent|transferred|paying)|first\s+(?:paid|sent|paying).*\bdays?\b"),
    ("counterparty.confirmed_fraud", r"confirmed|fraudster|known\s+fraud"),
    ("event.counterparty.first_seen", r"date\b.*first|first[\s\-]+seen"),
    ("counterparty.is_new", r"never\s+(?:\w+\s+){0,2}paid|paid\s+(?:\w+\s+){0,3}before|new\s+payee|payee\s+(?:is|was)\s+new|"
                            r"first\s+time|never\s+sent|never\s+transferred|is\s+new\b|known\s+payee|already\s+paid"),
    ("txn.amount_pct_of_monthly_avg", r"percent|per\s+cent|%|percentage"),
    ("event.customer.avg_monthly_out", r"average|monthly|usually\s+sends"),
    ("account.balance", r"balance|could\s+still\s+spend|available|can\s+still\s+spend|left\s+to\s+spend"),
    ("txn.hour", r"\bhour\b|o'clock|clock"),
    ("event.customer.account_age_days", r"account\s+(?:was\s+)?opened|account\s+is\s+(?:\w+\s+)?old|account\s+age|"
                                        r"opened\s+(?:\w+\s+){0,3}days|days?\s+old|age\s+of\s+the\s+account|since\s+the\s+account\s+was\s+opened"),
    ("event.customer.age_band", r"\bage\s+band\b|\bage\s+group\b|\baged?\b"),
    ("event.customer.segment", r"\bsegment\b"),
    ("event.customer.last_active_days", r"last\s+active|inactive|dormant|last\s+activity|last\s+used|since\s+(?:they|the\s+customer)\s+(?:was|were)\s+(?:last\s+)?active"),
    ("event.customer.home_geo", r"home|usual\s+(?:city|district|place|location)"),
    ("event.memo", r"\bmemo\b|\bnote\b|wrote|message|reference"),
    ("event.agent_id", r"\bagent\b"),
    ("event.merchant.category", r"merchant\s+(?:category|type|sells)|what\s+the\s+merchant\s+sells|kind\s+of\s+merchant|merchant'?s?\s+category|category\s+of\s+(?:the\s+)?merchant|sells"),
    ("event.merchant.country", r"merchant'?s?\s+country|country\s+of\s+the\s+merchant|merchant\s+(?:is\s+)?(?:based|located)|merchant\s+(?:is\s+)?in"),
    ("event.merchant.id", r"\bmerchant\b"),
    ("event.biller_category", r"bill(?:er)?'?s?\s+category|category\s+of\s+the\s+bill|kind\s+of\s+bill|type\s+of\s+bill|bill\s+(?:is\s+)?for|biller"),
    ("event.entry_mode", r"entry\s+mode|how\s+the\s+card\s+was\s+used|\bonline\b|point\s+of\s+sale|\bpos\b|in\s+person|in\s+store"),
    ("event.card_id", r"\bcard\b"),
    ("event.counterparty.bank", r"\bbank\b"),
    ("event.counterparty.name", r"\bname\b|\bcalled\b"),
    ("event.counterparty.account_id", r"payee|receiving\s+account|recipient'?s?\s+account|destination\s+account"),
    ("event.rail", r"\brail\b|\bnpsb\b|\bbeftn\b|\brtgs\b|\binternal\b|sent\s+(?:by|over|via|through|on|using)"),
    ("event.device_id", r"\bdevice\b|\bphone\b"),
    ("event.source_country", r"remittance\s+came|source\s+country|came\s+from"),
    ("event.source", r"salary|paid\s+the\s+salary|employer"),
    ("event.geo", r"\bwhere\b|\bplace\b|\blocation\b|\bcity\b|\bdistrict\b|\bmade\s+(?:in|from)\b|\bgeo\b|"
                  r"\b(?:happened|occurred)\s+(?:in|at|from)\b|\bcarried\s+out\s+in\b|\bfrom\b"),
    ("event.customer.id", r"\bcustomer\b.*\b(?:id|identifier)\b|customer\s+is"),
    ("event.account_id", r"\baccount\b"),
    ("event.amount", r"\bamount\b|\btaka\b|\bsum\b|\bvalue\b|\bsends?\b|\bpays?\b|\bcosts?\b|\bworth\b|\bsize\b"),
]


def identify(desc, op, value, raw_word, pre_filter, ctx, full):
    """Map a leaf description to a keyword; may fill in an implicit comparison."""
    feat = match_feature(desc, pre_filter)
    if feat is not None and feat != UNKNOWN:
        if op is None:
            return feat, "eq", True
        return feat, op, value
    if feat == UNKNOWN and _window(desc) is not None:
        return UNKNOWN, op or "eq", value if op else True

    # implicit comparisons said only by words
    if op is None:
        # event type: "it's a transfer"
        m = re.fullmatch(r"(?:it'?s|it\s+is|this\s+is|the\s+event\s+is|the\s+payment\s+is|this\s+event\s+is|"
                         r"the\s+event\s+type\s+is|the\s+type\s+of\s+event\s+is)\s+(?:an?\s+)?(.+?)", desc)
        if m:
            tv = _map_enum(m.group(1), TYPE_WORDS)
            if tv:
                return "event.type", "eq", tv
        if re.search(r"never\s+(?:\w+\s+){0,2}paid|new\s+payee|first\s+time|never\s+sent|never\s+transferred|"
                     r"payee\s+(?:is|was)\s+(?:a\s+)?new|payee\s+is\s+(?:a\s+)?(?:brand\s+)?new|is\s+new\b", desc):
            neg = re.search(r"\bnot\b|isn't|wasn't", desc)
            return "counterparty.is_new", "eq", not neg
        if re.search(r"(?:already|previously)\s+paid|paid\s+(?:\w+\s+){0,3}before|known\s+payee", desc):
            return "counterparty.is_new", "eq", False
        if re.search(r"confirmed|fraudster", desc):
            return "counterparty.confirmed_fraud", "eq", True
        if re.search(r"\bhome\b|usual\s+(?:city|district|place)", desc):
            neg = re.search(r"away|outside|\bnot\b|isn't|wasn't|other\s+than|elsewhere", desc)
            return "txn.geo_is_home", "eq", not neg
        for rx, val in RAIL_WORDS:
            if re.search(r"\b" + rx + r"\b", desc):
                return "event.rail", "eq", val
        for rx, val in SEGMENT_WORDS:
            if re.search(r"\b" + rx + r"\b", desc) and re.search(r"customer|segment|\bis\b|\bare\b", desc):
                return "event.customer.segment", "eq", val
        if re.search(r"\bonline\b", desc):
            return "event.entry_mode", "eq", "ONLINE"
        if re.search(r"point\s+of\s+sale|\bpos\b|in\s+person|in\s+store", desc):
            return "event.entry_mode", "eq", "POS"
        tv = None
        for rx, val in TYPE_WORDS:
            if re.search(r"\b(?:" + rx + r")\b", desc):
                tv = val
                break
        if tv:
            return "event.type", "eq", tv
        return UNKNOWN, "eq", True

    # geo_is_home vs home_geo depends on the value type
    if re.search(r"\bhome\b|usual\s+(?:city|district|place)", desc) and isinstance(value, bool) and op in ("eq", "neq"):
        return "txn.geo_is_home", op, value
    if re.search(r"\b(?:type|kind)\s+of\s+(?:event|payment)|event\s+type|\bevent\s+is\b", desc):
        return "event.type", op, value
    if op in ("in", "not_in") and isinstance(value, list) and value and all(
            _map_enum(str(w), TYPE_WORDS) for w in value if isinstance(w, str)) and \
            not re.search(r"rail|segment|age|mode", desc):
        if all(isinstance(w, str) for w in value):
            return "event.type", op, value

    for fact, rx in SIMPLE:
        if re.search(rx, desc):
            if fact == "event.customer.home_geo" and isinstance(value, bool):
                return "txn.geo_is_home", op, value
            if fact == "event.amount" and re.search(r"\bsince\b|\bminutes\b", desc):
                continue
            return fact, op, value
    return UNKNOWN, op, value


# ---------------------------------------------------------------- entry points

def compile_text(text):
    quotes = []
    t = _norm_text(_protect_quotes(text.replace("\u201c", '"').replace("\u201d", '"'), quotes)).lower()
    t = re.sub(r"\s+", " ", t)
    t = re.sub(r"\bfor\s+(?:a|an|any)\s+(transfer|mfs cash-?out|cash-?out|card payment|bill payment)\s+(?:where|when|in which|if)\b",
               r"if it's a \1, and", t)
    decision, reason, freeze, stop, rest = read_outcome(t)
    cond_text = condition_text(rest)
    ctx = Ctx(quotes)
    prepared = _prepare(" " + cond_text + " ", ctx)
    when = parse_cond(_tokens(prepared), ctx)
    return {"when": when, "decision": decision, "reason": reason,
            "freeze": bool(freeze and decision == "DECLINE"), "stop": stop}


def compile_ruleset(rs):
    rules = []
    try:
        enabled = [r for r in rs["rules"] if r.get("enabled") is True]
        enabled.sort(key=lambda r: (r["priority"], r["id"]))
        for r in enabled:
            try:
                c = compile_text(r["text"])
            except Exception as exc:
                print("rule skipped:", r.get("id"), repr(exc))
                continue
            c["id"] = r["id"]
            rules.append(c)
    except CompileError:
        raise
    except Exception as exc:  # any parser crash is a compile failure, never a 500
        raise CompileError(repr(exc))
    return {"version": rs.get("version"), "rules": rules}
