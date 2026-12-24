"""Just enough KQL for the demo's Resource Graph: where, extend, project, project-away, mv-expand, order/sort, take/limit,
distinct and summarize over plain rows, with the common functions and operators. Anything else raises Unsupported.
Times are ISO strings ("2026-12-06T10:00:00Z"), so they compare as text."""
import json
import re
from datetime import datetime, timedelta, timezone

_TOKEN = re.compile(r"""\s*(?:
    (?P<str>@?'(?:[^'\\]|\\.)*'|@?"(?:[^"\\]|\\.)*")
  | (?P<span>\d+(?:\.\d+)?(?:d|h|m|s)\b)
  | (?P<num>\d+(?:\.\d+)?)
  | (?P<op>!in~|!in|in~|==|!=|=~|!~|>=|<=|!contains|!has|!startswith|[()\[\],.=<>+\-*/])
  | (?P<name>[A-Za-z_][\w-]*)
)""", re.X)


class Unsupported(Exception):
    pass


def tokens(text):
    out, pos = [], 0
    while pos < len(text):
        found = _TOKEN.match(text, pos)
        if not found or found.end() == pos:
            if text[pos:].strip() == "":
                break
            raise Unsupported(f"can't read: {text[pos:pos + 40]}")
        kind = found.lastgroup
        value = found.group(kind)
        if kind == "span":
            value = timedelta(**{_SPAN_UNITS[value[-1]]: float(value[:-1])})
        if kind == "str":
            verbatim = value.startswith("@")
            inner = value[2:-1] if verbatim else value[1:-1]
            value = inner if verbatim else re.sub(r"\\(.)", r"\1", inner)
        out.append((kind, value))
        pos = found.end()
    return out


_SPAN_UNITS = {"d": "days", "h": "hours", "m": "minutes", "s": "seconds"}


def _iso(moment):
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _todatetime(value):
    try:
        return _iso(datetime.fromisoformat(str(value).replace("Z", "+00:00")))
    except ValueError:
        return None


def _get(value, key):
    if isinstance(value, dict):
        if key in value:
            return value[key]
        lowered = str(key).lower()
        return next((v for k, v in value.items() if str(k).lower() == lowered), None)
    if isinstance(value, list) and isinstance(key, int):
        return value[key] if -len(value) <= key < len(value) else None
    if isinstance(value, str) and value[:1] in "[{":
        try:
            return _get(json.loads(value), key)
        except ValueError:
            return None
    return None


def _text(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return value if isinstance(value, str) else json.dumps(value)


def _number(value, cast):
    try:
        return cast(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


FUNCTIONS = {
    "tostring": lambda v: _text(v),
    "tolower": lambda v: _text(v).lower(),
    "toupper": lambda v: _text(v).upper(),
    "toint": lambda v: _number(v, lambda x: int(float(x))),
    "tolong": lambda v: _number(v, lambda x: int(float(x))),
    "todouble": lambda v: _number(v, float),
    "toreal": lambda v: _number(v, float),
    "tobool": lambda v: v if isinstance(v, bool) else str(v).lower() == "true" if v is not None else None,
    "todynamic": lambda v: json.loads(v) if isinstance(v, str) and v[:1] in "[{" else v,
    "parse_json": lambda v: json.loads(v) if isinstance(v, str) and v[:1] in "[{" else v,
    "isnotempty": lambda v: v not in (None, "", [], {}),
    "isempty": lambda v: v in (None, "", [], {}),
    "isnotnull": lambda v: v is not None,
    "isnull": lambda v: v is None,
    "array_length": lambda v: len(v) if isinstance(v, list) else None,
    "bag_keys": lambda v: list(v) if isinstance(v, dict) else [],
    "strlen": lambda v: len(_text(v)),
    "coalesce": lambda *vs: next((v for v in vs if v not in (None, "")), None),
    "strcat": lambda *vs: "".join(_text(v) for v in vs),
    "iff": lambda c, a, b: a if c else b,
    "iif": lambda c, a, b: a if c else b,
    "not": lambda v: not v,
    "split": lambda v, sep: _text(v).split(sep),
    "extract": lambda pattern, group, v: (lambda m: m.group(int(group)) if m else "")(re.search(pattern, _text(v))),
    "tostring_array": lambda v: v,
    "substring": lambda v, start, length=None: _text(v)[int(start):] if length is None else _text(v)[int(start):int(start) + int(length)],
    "todatetime": _todatetime,
    "now": lambda: _iso(datetime.now(timezone.utc)),
    "ago": lambda span: _iso(datetime.now(timezone.utc) - span),
}


class Parser:
    def __init__(self, text):
        self.toks = tokens(text)
        self.i = 0

    def peek(self, offset=0):
        return self.toks[self.i + offset] if self.i + offset < len(self.toks) else (None, None)

    def take(self, value=None):
        tok = self.peek()
        if value is not None and tok[1] != value and not (tok[0] == "name" and str(tok[1]).lower() == value):
            raise Unsupported(f"expected {value}, got {tok[1]}")
        self.i += 1
        return tok

    def done(self):
        return self.i >= len(self.toks)

    # expr := or
    def expr(self):
        left = self.and_()
        while self.peek()[0] == "name" and self.peek()[1].lower() == "or":
            self.take()
            right = self.and_()
            left = (lambda a, b: lambda r: bool(a(r)) or bool(b(r)))(left, right)
        return left

    def and_(self):
        left = self.compare()
        while self.peek()[0] == "name" and self.peek()[1].lower() == "and":
            self.take()
            right = self.compare()
            left = (lambda a, b: lambda r: bool(a(r)) and bool(b(r)))(left, right)
        return left

    def compare(self):
        left = self.additive()
        kind, op = self.peek()
        word = str(op).lower() if kind == "name" else op
        if word in ("==", "!=", "=~", "!~", ">", "<", ">=", "<=", "contains", "!contains", "has", "!has",
                    "startswith", "!startswith", "endswith", "contains_cs", "has_cs"):
            self.take()
            right = self.additive()
            return _compare(word, left, right)
        if word in ("in", "in~", "!in", "!in~"):
            self.take()
            values = self.list_()
            insensitive = word.endswith("~")
            negate = word.startswith("!")

            def test(r, left=left):
                value = left(r)
                pool = [v for f in values for v in (f(r) if isinstance(f(r), list) else [f(r)])]
                if insensitive:
                    hit = _text(value).lower() in {_text(v).lower() for v in pool}
                else:
                    hit = value in pool or _text(value) in {_text(v) for v in pool}
                return hit != negate
            return test
        return left

    def list_(self):
        self.take("(")
        items = []
        while self.peek()[1] != ")":
            items.append(self.expr())
            if self.peek()[1] == ",":
                self.take()
        self.take(")")
        return items

    def additive(self):
        left = self.unary()
        while self.peek()[1] in ("+", "-") and self.peek()[0] == "op":
            op = self.take()[1]
            right = self.unary()
            left = (lambda a, b, op: lambda r: _arith(op, a(r), b(r)))(left, right, op)
        return left

    def unary(self):
        if self.peek() == ("op", "-"):  # a negative number, as in split(x, '/')[-1]
            self.take()
            inner = self.unary()
            return lambda r, i=inner: -i(r) if i(r) is not None else None
        if self.peek()[1] == "(":
            self.take()
            inner = self.expr()
            self.take(")")
            return self.postfix(inner)
        kind, value = self.peek()
        if kind == "str":
            self.take()
            return lambda r, v=value: v
        if kind == "num":
            self.take()
            number = float(value) if "." in value else int(value)
            return lambda r, v=number: v
        if kind == "span":
            self.take()
            return lambda r, v=value: v
        if kind == "name":
            lowered = value.lower()
            if lowered in ("true", "false"):
                self.take()
                return lambda r, v=lowered == "true": v
            if lowered == "dynamic":
                self.take()
                self.take("(")
                depth, parts = 1, []
                while depth:
                    tok = self.take()
                    depth += tok[1] == "(" or tok[1] == "["
                    depth -= tok[1] == ")" or tok[1] == "]"
                    parts.append(tok)
                literal = _literal(parts[:-1])
                return lambda r, v=literal: v
            if self.peek(1)[1] == "(":
                self.take()
                func = FUNCTIONS.get(lowered)
                if func is None:
                    raise Unsupported(f"function {value}")
                args = self.list_()
                return self.postfix(lambda r, f=func, a=args: f(*[x(r) for x in a]))
            self.take()
            return self.postfix(lambda r, k=value: _get(r, k))
        raise Unsupported(f"unexpected {value}")

    def postfix(self, base):
        while True:
            if self.peek()[1] == "." and self.peek(1)[0] == "name":
                self.take()
                key = self.take()[1]
                base = (lambda b, k: lambda r: _get(b(r), k))(base, key)
            elif self.peek()[1] == "[":
                self.take()
                index = self.expr()
                self.take("]")
                base = (lambda b, x: lambda r: _get(b(r), x(r)))(base, index)
            else:
                return base


def _literal(parts):
    text = "".join(json.dumps(v) if k == "str" else str(v) for k, v in parts)
    try:
        return json.loads(text)
    except ValueError:
        raise Unsupported(f"dynamic({text[:40]})")


def _arith(op, a, b):
    if a is None or b is None:
        return None
    return a + b if op == "+" else a - b


def _compare(op, left, right):
    def test(r):
        a, b = left(r), right(r)
        if op in ("==", "!="):
            same = a == b or (a is not None and b is not None and _text(a) == _text(b))
            return same if op == "==" else not same
        if op in ("=~", "!~"):
            same = _text(a).lower() == _text(b).lower()
            return same if op == "=~" else not same
        if op in (">", "<", ">=", "<="):
            if a is None or b is None:
                return False
            try:
                a, b = (float(a), float(b)) if not isinstance(a, str) or not isinstance(b, str) else (a, b)
            except (TypeError, ValueError):
                a, b = _text(a), _text(b)
            return {">": a > b, "<": a < b, ">=": a >= b, "<=": a <= b}[op]
        negate = op.startswith("!")
        word = op.lstrip("!")
        ta, tb = (_text(a), _text(b)) if word.endswith("_cs") else (_text(a).lower(), _text(b).lower())
        word = word.replace("_cs", "")
        hit = {"contains": tb in ta, "has": tb in ta, "startswith": ta.startswith(tb), "endswith": ta.endswith(tb)}[word]
        return hit != negate
    return test


def _assignments(text):
    parser = Parser(text)
    out = []
    while not parser.done():
        if parser.peek(1)[1] == "=" and parser.peek()[0] == "name":
            name = parser.take()[1]
            parser.take("=")
            out.append((name, parser.expr()))
        else:
            start = parser.i
            func = parser.expr()
            names = [v for k, v in parser.toks[start:parser.i] if k == "name"]
            out.append((names[-1] if names else f"Column{len(out) + 1}", func))
        if parser.peek()[1] == ",":
            parser.take()
    return out


def _unique(values, limit=None):
    out = []
    for v in values:
        if v is not None and v not in out:
            out.append(v)
    return out[:limit] if limit else out


def _limit(args, row):
    return int(args[-1](row)) if row is not None else None


_AGGREGATES = {
    "count": lambda rows, args: len(rows),
    "take_any": lambda rows, args: next((v for v in (args[0](r) for r in rows) if v not in (None, "")), None),
    "make_set": lambda rows, args: _unique([args[0](r) for r in rows], _limit(args, rows[0]) if len(args) > 1 else None),
    "make_set_if": lambda rows, args: _unique([args[0](r) for r in rows if args[1](r)], _limit(args, rows[0]) if len(args) > 2 else None),
    "min": lambda rows, args: min((v for v in (args[0](r) for r in rows) if v is not None), default=None),
    "max": lambda rows, args: max((v for v in (args[0](r) for r in rows) if v is not None), default=None),
    "sum": lambda rows, args: sum(v for v in (args[0](r) for r in rows) if v is not None),
}


def _summarize(rows, text):
    """summarize name=aggregate(args), … [by column, …]: count, make_set(_if), min, max, sum and take_any."""
    parser, aggs, keys = Parser(text), [], []
    while not parser.done() and str(parser.peek()[1]).lower() != "by":
        name = f"Column{len(aggs) + 1}"
        if parser.peek(1)[1] == "=":
            name = parser.take()[1]
            parser.take("=")
        func, args = str(parser.take()[1]).lower(), []
        if func not in _AGGREGATES:
            raise Unsupported(f"summarize {func}")
        parser.take("(")
        while parser.peek()[1] != ")":
            args.append(parser.expr())
            if parser.peek()[1] == ",":
                parser.take()
        parser.take(")")
        aggs.append((name, func, args))
        if parser.peek()[1] == ",":
            parser.take()
    if not parser.done():
        parser.take("by")
        keys = [(name, func) for name, func in _assignments(" ".join(str(v) for _, v in parser.toks[parser.i:]))]
    groups = {}
    for r in rows:
        groups.setdefault(json.dumps([f(r) for _, f in keys], default=str), []).append(r)
    return [{**{name: f(members[0]) for name, f in keys}, **{name: _AGGREGATES[func](members, args) for name, func, args in aggs}}
            for members in groups.values()]


def split_pipes(kql):
    parts, depth, quote, start = [], 0, None, 0
    for i, ch in enumerate(kql):
        if quote:
            quote = None if ch == quote else quote
        elif ch in "'\"":
            quote = ch
        elif ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        elif ch == "|" and depth == 0:
            parts.append(kql[start:i].strip())
            start = i + 1
    parts.append(kql[start:].strip())
    return parts


def run(rows, stages):
    """Apply KQL stages (the parts after the table name) to rows of dicts."""
    for stage in stages:
        verb, _, rest = stage.partition(" ")
        verb = verb.lower()
        if verb == "where":
            test = Parser(rest).expr()
            rows = [r for r in rows if test(r)]
        elif verb == "extend":
            pairs = _assignments(rest)
            rows = [{**r, **{name: f(r) for name, f in pairs}} for r in rows]
        elif verb == "project":
            pairs = _assignments(rest)
            rows = [{name: f(r) for name, f in pairs} for r in rows]
        elif verb == "project-away":
            drop = {n.strip().lower() for n in rest.split(",")}
            rows = [{k: v for k, v in r.items() if k.lower() not in drop} for r in rows]
        elif verb == "mv-expand":
            (name, func), = _assignments(rest)
            rows = [{**r, name: item} for r in rows for item in (func(r) if isinstance(func(r), list) else [])]
        elif verb in ("order", "sort"):
            for key in reversed([k.strip() for k in rest[3:].split(",")]):
                name, _, direction = key.partition(" ")
                rows.sort(key=lambda r: (_get(r, name) is None, _text(_get(r, name)).lower()),
                          reverse=direction.strip().lower() != "asc")
        elif verb in ("take", "limit", "top") and rest.strip().isdigit():
            rows = rows[:int(rest)]
        elif verb == "summarize":
            rows = _summarize(rows, rest)
        elif verb == "distinct":
            names = [n.strip() for n in rest.split(",")]
            seen, out = set(), []
            for r in rows:
                key = tuple(_text(_get(r, n)) for n in names)
                if key not in seen:
                    seen.add(key)
                    out.append({n: _get(r, n) for n in names})
            rows = out
        else:
            raise Unsupported(f"{verb} …")
    return rows
