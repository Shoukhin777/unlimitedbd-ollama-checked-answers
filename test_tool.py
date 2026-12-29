import contextlib, io, json, threading, unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import core, tool


class CalculatorTest(unittest.TestCase):
    def test_results(self):
        for x, y in {"round((1200+300)*1.15, 2)": 1725, "7/2": 3.5, "-2**2": -4, "2**10": 1024, "0.1+0.2": 0.3,
                     'weekday("2026-12-16")': "Wednesday", 'add_days("2026-12-30", 5)': "2027-01-04",
                     'days_between("2026-01-31","2026-02-05")': 5, 'minutes_between("22:30","06:00")': 450,
                     'in_subnet("192.0.2.9","192.0.2.0/29")': "no", 'usable_hosts("192.0.2.0/29")': 6}.items():
            self.assertEqual(core.calculate(x), y, x)

    def test_everything_else_is_refused(self):
        for x in ('__import__("os")', "open('x')", "a", "[1]", "1 if 1 else 2", "9**999", "1/0", "(1).real", "'a'*9", "(-8)**0.5",
                  "round(1, ndigits=1)", "", "1" * 400, 'minutes_between("25:00","01:00")'):
            with self.assertRaises(ValueError, msg=x):
                core.calculate(x)


class FaultTest(unittest.TestCase):
    def test_wrong_sums(self):
        self.assertEqual(core.wrong_sums("So 500 + 500 + 300 = 1400."), [("500 + 500 + 300", "1400", 1300)])
        self.assertEqual(core.wrong_sums("1,250 × 4 = 5,000 and 10 / 3 = 3.33 and 2 + 2 = 4"), [])
        self.assertEqual(core.wrong_sums("a) x = 5, y=3+z = 9, 2026-12-29 = today"), [])

    def test_faults(self):
        self.assertEqual(core.faults("hi", "hello"), [])
        self.assertEqual(core.faults("hi", " "), ["it is empty"])
        self.assertEqual(core.faults("hi", "hel", False), ["it stopped before the end"])
        self.assertIn("JSON", core.faults("Reply with only JSON", "Sure: {}")[0])
        self.assertEqual(core.faults("Reply with only JSON", '```json\n{"a": 1}\n```'), [])
        self.assertIn("parse", core.faults("code", "```python\ndef x(:\n```")[0])
        self.assertIn("repeats", core.faults("x", "\n".join(["the same long line again and again"] * 6))[0])
        self.assertIn("Bangla", core.faults("বাংলাদেশের রাজধানী কোথায়?", "The capital is Dhaka.")[0])
        self.assertEqual(core.faults("বাংলাদেশের রাজধানী কোথায়?", "বাংলাদেশের রাজধানী ঢাকা।"), [])


class FakeOllama(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.seen.append(body)
        step = self.server.script.pop(0)
        if isinstance(step, int):
            self.send_response(step)
            self.end_headers()
            return self.wfile.write(b'{"error":"model not found"}')
        message = {"role": "assistant", "content": step} if isinstance(step, str) else {"role": "assistant", "content": "", **step}
        data = json.dumps({"message": message, "done": True, "done_reason": "stop"}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def calc(expression):
    return {"tool_calls": [{"function": {"name": "calculator", "arguments": {"expression": expression}}}]}


class AskTest(unittest.TestCase):
    def ask(self, script, *args):
        s = ThreadingHTTPServer(("127.0.0.1", 0), FakeOllama)
        s.script, s.seen = list(script), []
        threading.Thread(target=s.serve_forever, daemon=True).start()
        out, err = io.StringIO(), io.StringIO()
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = tool.main(["--url", f"http://127.0.0.1:{s.server_port}", "--model", "m", *args])
        finally:
            s.shutdown()
            s.server_close()
        self.assertEqual(s.script, [])
        return code, out.getvalue(), err.getvalue(), s.seen

    def test_calculator_result_reaches_the_final_reply(self):
        code, out, _, seen = self.ask([calc("(500+500+300)*2"), "The total is 2600.", "It costs 2600 taka."], "What is the cost?")
        self.assertEqual((code, out), (0, "It costs 2600 taka.\n"))
        self.assertEqual(seen[1]["messages"][-1], {"role": "tool", "tool_name": "calculator", "content": "2600"})
        self.assertIn("(500+500+300)*2 = 2600", seen[2]["messages"][-1]["content"])
        self.assertNotIn("tools", seen[2])

    def test_wrong_sum_is_repaired(self):
        code, out, _, seen = self.ask(["note", "500 + 300 = 900", "500 + 300 = 800"], "--json", "Add them")
        report = json.loads(out)
        self.assertEqual((code, report["answer"]), (0, "500 + 300 = 800"))
        self.assertEqual(report["repaired"], ["500 + 300 is 800, not 900"])
        self.assertFalse(report["verified"])

    def test_fault_that_stays_is_shown(self):
        code, out, err, _ = self.ask(["note", "no", "still no"], "Reply with only JSON")
        self.assertEqual(code, 1)
        self.assertIn("not valid JSON", err)

    def test_forbidden_calculation_is_refused_but_the_answer_goes_on(self):
        _, _, _, seen = self.ask([calc('__import__("os")'), "note", "done"], "Do it")
        self.assertIn("not allowed", seen[1]["messages"][-1]["content"])

    def test_translation_skips_the_working_note(self):
        self.assertEqual(self.ask(["Hola"], "Translate to Spanish: hello")[1], "Hola\n")

    def test_reviewer(self):
        _, out, _, seen = self.ask(["note", "Dhaka", "No errors found."], "--json", "--reviewer", "r", "Capital?")
        self.assertEqual([x["model"] for x in seen], ["m", "m", "r"])
        self.assertNotIn("first_answer", json.loads(out))
        _, out, _, _ = self.ask(["note", "Sylhet", "The capital is Dhaka.", "Dhaka"], "--json", "--reviewer", "r", "Capital?")
        self.assertEqual((json.loads(out)["first_answer"], json.loads(out)["answer"]), ("Sylhet", "Dhaka"))

    def test_missing_model_and_long_request(self):
        code, _, err, _ = self.ask([404], "Hello?")
        self.assertEqual(code, 2)
        self.assertIn("model not found", err)
        code, _, err, seen = self.ask([], "word " * 20000)
        self.assertEqual((code, seen), (2, []))
        self.assertIn("too long", err)

    def test_calculator_only(self):
        self.assertEqual(self.ask([], "--calc", "2*21")[1], "42\n")


if __name__ == "__main__":
    unittest.main()
