"""Ask a local Ollama model, and check the answer before you see it.

  python tool.py --model MODEL [--reviewer OTHER_MODEL] "question"

The model works the problem out first with an exact calculator, then writes the reply. Mechanical
faults get one repair. A second model can review it. Created and owned by Shoukhin."""
import argparse, json, re, sys, time, urllib.error, urllib.request
import core

SYSTEM = ("Answer the request directly and completely in the language it is written in. State assumptions. "
          "If you do not know something, say so. Do not invent facts, sources or test results.")
WORK = ("\n\nBefore the final reply, work it out: list the given facts, the rule that applies and the calculation, and check the "
        "result once. Use the calculator for every sum, date, time and subnet. This is a working note, so ignore any length "
        "or format limit for now.")
CALCULATOR = {"type": "function", "function": {
    "name": "calculator",
    "description": "Exact results. Numbers with + - * / // % ** ( ), round, ceil, floor, min, max, abs, and: "
                   'add_days("2026-01-31", 5), days_between("2026-01-31", "2026-02-05"), weekday("2026-01-31"), '
                   'minutes_between("09:00", "17:30"), in_subnet("192.0.2.9", "192.0.2.0/24"), usable_hosts("192.0.2.0/24").',
    "parameters": {"type": "object", "required": ["expression"], "properties": {"expression": {
        "type": "string", "description": "One whole expression, for example round((1200 + 300) * 1.15, 2)"}}}}}
SIMPLE = re.compile(r"^\s*(please\s+)?(translate|summari[sz]e|rewrite|rephrase|proofread|shorten)\b", re.I)


class Ollama:
    def __init__(self, url="http://127.0.0.1:11434", context=8192, predict=2000, timeout=900):
        self.url, self.context, self.predict, self.timeout = url.rstrip("/"), context, predict, timeout
        self.open = urllib.request.build_opener(urllib.request.ProxyHandler({})).open

    def chat(self, model, messages, tools=None, predict=None):
        predict = predict or self.predict
        # Ollama cuts a prompt that is too long without saying so. This high estimate stops that from happening unseen.
        size = sum(len(m.get("content") or "") for m in messages) / 2.5 + 200
        if size + predict > self.context:
            raise ValueError("the request is too long for --context " + str(self.context))
        body = {"model": model, "messages": messages, "stream": False,
                "options": {"temperature": 0.2, "num_ctx": self.context, "num_predict": predict}}
        if tools:
            body["tools"] = tools
        request = urllib.request.Request(self.url + "/api/chat", data=json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json"})
        with self.open(request, timeout=self.timeout) as r:
            reply = json.loads(r.read())
        message = reply["message"]
        return (message.get("content") or "").strip(), message.get("tool_calls") or [], reply.get("done_reason") == "stop"


def work(ollama, model, messages, rounds=6):
    """The working note, with the calculator answering in between."""
    talk = messages[:-1] + [{"role": "user", "content": messages[-1]["content"] + WORK}]
    said, exact = [], []
    for n in range(rounds):
        text, calls, _ = ollama.chat(model, talk, [CALCULATOR] if n < rounds - 1 else None)
        if text:
            said.append(text)
        if not calls:
            break
        talk.append({"role": "assistant", "content": text, "tool_calls": calls})
        for call in calls[:8]:
            f = call.get("function") or {}
            arguments = f.get("arguments") if isinstance(f.get("arguments"), dict) else {}
            expression = str(arguments.get("expression", ""))
            try:
                if f.get("name") != "calculator":
                    raise ValueError("there is only a calculator")
                result = str(core.calculate(expression))
                exact.append(expression.strip() + " = " + result)
            except ValueError as e:
                result = "error: " + str(e)
            talk.append({"role": "tool", "tool_name": "calculator", "content": result})
    note = "\n".join(said)
    exact += [f"{x} = {right}" for x, _, right in core.wrong_sums(note)]
    return note, list(dict.fromkeys(exact))


def reply(ollama, model, request, messages):
    """One answer, and at most one repair. Returns the better one with the faults that are left."""
    text, _, whole = ollama.chat(model, messages)
    bad = core.faults(request, text, whole)
    if not bad:
        return text, [], []
    if bad == ["it stopped before the end"]:
        again, predict = messages, min(ollama.predict * 2, ollama.context // 2)
    else:
        again = messages + [{"role": "assistant", "content": text[:6000]}, {"role": "user", "content":
                            "That reply has a fault: " + "; ".join(bad) + ". Give the complete corrected reply only."}]
        predict = None
    try:
        text2, _, whole2 = ollama.chat(model, again, predict=predict)
    except (OSError, ValueError, KeyError):
        return text, bad, []
    bad2 = core.faults(request, text2, whole2)
    return (text2, bad2, bad) if len(bad2) <= len(bad) else (text, bad, [])


def ask(ollama, model, request, reviewer=None):
    start = time.monotonic()
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": request}]
    note, exact, final = "", [], messages
    if not SIMPLE.search(request):
        note, exact = work(ollama, model, messages)
        final = messages + [{"role": "user", "content": "Your own working note for this request:\n" + note[-6000:] +
                             ("\n\nExact calculator results. A different figure in the note is a mistake:\n" + "\n".join(exact) if exact else "") +
                             "\n\nNow give the final reply to the request above, following its language, length and format. Do not mention the note."}]
    text, bad, repaired = reply(ollama, model, request, final)
    out = {"answer": text, "model": model, "faults": bad, "repaired": repaired, "calculated": exact, "verified": False}
    if reviewer:
        try:
            notes, _, _ = ollama.chat(reviewer, [
                {"role": "system", "content": "You are a strict independent reviewer. List concrete factual, logical, arithmetic or code "
                 "errors in the ANSWER to the REQUEST. If you find none, write exactly: No errors found. Do not rewrite the answer."},
                {"role": "user", "content": "REQUEST:\n" + request + "\n\nANSWER:\n" + text}])
            out["review"] = {"model": reviewer, "notes": notes}
            if not re.match(r"\W*no errors found", notes, re.I):
                new, bad, _ = reply(ollama, model, request, messages + [
                    {"role": "assistant", "content": text}, {"role": "user", "content": "A reviewer reported:\n" + notes[:4000] +
                     "\n\nCheck each point yourself. Correct only what is really wrong, and give the complete final reply only."}])
                if not bad:
                    out.update(first_answer=text, answer=new, faults=[])
        except (OSError, ValueError, KeyError) as e:
            out["review"] = {"model": reviewer, "error": type(e).__name__ + ": " + str(e)[:200]}
    out["seconds"] = round(time.monotonic() - start, 1)
    return out


def main(argv=None):
    p = argparse.ArgumentParser(description="Ask a local Ollama model and check the answer")
    p.add_argument("request", nargs="?", help="the question; leave out to read it from standard input")
    p.add_argument("--model")
    p.add_argument("--reviewer", help="a second model that looks for errors")
    p.add_argument("--url", default="http://127.0.0.1:11434")
    p.add_argument("--context", type=int, default=8192)
    p.add_argument("--json", action="store_true", help="print the full report")
    p.add_argument("--calc", metavar="EXPRESSION", help="only use the calculator")
    a = p.parse_args(argv)
    try:
        if a.calc:
            print(core.calculate(a.calc))
            return 0
        if not a.model:
            p.error("give --model")
        request = a.request or sys.stdin.read()
        if not request.strip():
            p.error("give a question")
        out = ask(Ollama(a.url, a.context), a.model, request, a.reviewer)
    except urllib.error.HTTPError as e:
        print("Ollama refused the request:", e.code, e.read(300).decode(errors="replace"), file=sys.stderr)
        return 2
    except (OSError, ValueError, KeyError) as e:
        print("no answer:", e, file=sys.stderr)
        return 2
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        print(out["answer"])
        for f in out["faults"]:
            print("warning:", f, file=sys.stderr)
    return 1 if out["faults"] else 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")  # Windows consoles
    raise SystemExit(main())
