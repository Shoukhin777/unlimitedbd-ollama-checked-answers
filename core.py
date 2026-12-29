"""Checks around a local model: an exact calculator and mechanical fault tests. No network, no execution."""
import ast, collections, datetime, ipaddress, json, math, re


def _day(x):
    return datetime.date.fromisoformat(x)


def _minutes(x):
    h, m = x.split(":")
    if not (0 <= int(h) < 24 and 0 <= int(m) < 60):
        raise ValueError("not a time")
    return int(h) * 60 + int(m)


def _hosts(n):
    size = ipaddress.ip_network(n, strict=False).num_addresses
    return size if size <= 2 else size - 2


FUNCTIONS = {
    "round": round, "ceil": math.ceil, "floor": math.floor, "min": min, "max": max, "abs": abs,
    "add_days": lambda d, n: (_day(d) + datetime.timedelta(days=int(n))).isoformat(),
    "days_between": lambda a, b: (_day(b) - _day(a)).days,
    "weekday": lambda d: _day(d).strftime("%A"),
    "minutes_between": lambda a, b: (_minutes(b) - _minutes(a)) % 1440,
    "in_subnet": lambda i, n: "yes" if ipaddress.ip_address(i) in ipaddress.ip_network(n, strict=False) else "no",
    "usable_hosts": _hosts}
OPERATORS = {ast.Add: lambda a, b: a + b, ast.Sub: lambda a, b: a - b, ast.Mult: lambda a, b: a * b,
             ast.Div: lambda a, b: a / b, ast.FloorDiv: lambda a, b: a // b, ast.Mod: lambda a, b: a % b}


def calculate(text):
    """Numbers, + - * / // % **, and the functions above. Everything else is refused; nothing is executed."""
    if len(text) > 300:
        raise ValueError("expression too long")

    def go(n):
        if isinstance(n, ast.Constant) and type(n.value) in (int, float, str):
            return n.value
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
            v = go(n.operand)
            return -v if isinstance(n.op, ast.USub) else v
        if isinstance(n, ast.BinOp):
            a, b = go(n.left), go(n.right)
            if type(a) not in (int, float) or type(b) not in (int, float):
                raise ValueError("numbers only")
            if isinstance(n.op, ast.Pow):
                if abs(b) > 64 or abs(a) > 1e6:
                    raise ValueError("number too large")
                return a ** b
            if type(n.op) in OPERATORS:
                return OPERATORS[type(n.op)](a, b)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in FUNCTIONS and not n.keywords and len(n.args) <= 8:
            return FUNCTIONS[n.func.id](*map(go, n.args))
        raise ValueError("not allowed in the calculator")
    try:
        v = go(ast.parse(text.strip(), mode="eval").body)
    except (SyntaxError, TypeError, OverflowError, ZeroDivisionError, RecursionError) as e:
        raise ValueError(str(e) or type(e).__name__) from None
    if isinstance(v, complex) or isinstance(v, float) and not math.isfinite(v):
        raise ValueError("no real result")
    if isinstance(v, float):
        v = int(v) if v.is_integer() and abs(v) < 1e15 else round(v, 6)
    return v


def wrong_sums(text):
    """Find sums the model wrote itself with a wrong result: [(expression, stated, correct)]."""
    t = re.sub(r"(?<=\d),(?=\d{3})", "", text).replace("×", "*").replace("÷", "/").replace("−", "-")
    out = []
    number = r"\d+(?:\.\d+)?"
    pattern = rf"(?<![\w.)=*/+-])((?:\(?\s*{number}\s*\)?\s*[+\-*/]\s*)+\(?\s*{number}\s*\)?)\s*=\s*\$?(-?{number})(?![\d.]*\s*[+\-*/(%])"
    for x, stated in re.findall(pattern, t):
        try:
            right = calculate(x)
        except ValueError:
            continue
        # A result written with fewer digits is rounding, not an error.
        digits = len(stated.partition(".")[2])
        if abs(right - float(stated)) > 0.5001 * 10 ** -digits:
            out.append((x.strip(), stated, right))
    return out


def script_share(text, low, high):
    letters = [c for c in text if c.isalpha()]
    return sum(low <= c <= high for c in letters) / max(1, len(letters))


def faults(request, answer, complete=True):
    """Mechanical faults only. Passing says nothing about whether the answer is true."""
    out = []
    if not answer.strip():
        return ["it is empty"]
    if not complete:
        out.append("it stopped before the end")
    lines = [x.strip() for x in answer.splitlines() if len(x.strip()) > 25 and not x.strip().startswith("|")]
    if lines and collections.Counter(lines).most_common(1)[0][1] >= 5:
        out.append("it repeats the same line")
    for block in re.findall(r"```(?:python|py)[ \t]*\n(.*?)```", answer, re.S):
        try:
            ast.parse(block)
        except (SyntaxError, ValueError) as e:
            out.append("a Python block does not parse: " + str(e)[:90])
            break
    if re.search(r"\bonly\b.{0,20}\bjson\b|\bjson\b.{0,10}\bonly\b", request, re.I):
        try:
            json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", answer.strip()))
        except ValueError:
            out.append("the reply is not valid JSON on its own")
    prose = re.sub(r"```.*?```", "", answer, flags=re.S)
    if script_share(request, "\u0980", "\u09ff") > 0.7 and "English" not in request and script_share(prose, "\u0980", "\u09ff") < 0.5:
        out.append("the request is in Bangla but the answer is not")
    for x, stated, right in wrong_sums(answer)[:3]:
        out.append(f"{x} is {right}, not {stated}")
    return out
