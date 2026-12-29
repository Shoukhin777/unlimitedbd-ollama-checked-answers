# Ollama Checked Answers

Ask a local Ollama model with an exact calculator, automatic fault checks, one repair and an optional second-model review.

**Created and owned by Shoukhin.** Python 3.10 or later, standard library only.

Small local models often fail in ways a program can see: a sum is wrong, the reply stops halfway, the JSON is broken, or the answer comes in the wrong language. This tool checks for those before you read the answer.

1. **Work first.** The model writes a working note and uses an exact calculator for sums, dates, times and subnets.
2. **Reply.** It then writes the reply, with the exact results in front of it.
3. **Check.** The tool looks for faults and recalculates every sum in the text.
4. **Repair.** A faulty reply gets one more try. The better one is kept, and faults that remain are shown.
5. **Review (optional).** A second model looks for errors, and the first one may correct its answer.

## Usage

    python tool.py --model gemma4:12b "A shop sells 3 bags at 1,250 taka with 15% off. What is the total?"
    python tool.py --model MODEL --reviewer OTHER_MODEL --json "Which day is 45 days after 2026-12-16?"
    echo "Translate to Bangla: good morning" | python tool.py --model MODEL

The exit status is 0 for a clean reply, 1 if faults remain and 2 if there was no answer.

The calculator also works alone:

    python tool.py --calc 'usable_hosts("192.0.2.0/27")'

It reads the expression itself and allows only numbers and a short list of functions. It never uses `eval`.

## Checks

Empty or cut-off replies, a line repeated five times, Python blocks that do not parse, invalid JSON when only JSON was asked for, a non-Bangla answer to a Bangla question, and wrong sums. A request that is too long for `--context` is refused, because Ollama would cut it without telling you.

## Limits

The checks find mechanical faults and wrong sums, not false facts. The report always says verified: false. The model must support tool calling. Several model calls make it slower than a plain chat.

**What it touches:** Sends your question to the Ollama address you give. Nothing a model writes is executed.

## Tests

    python -m unittest -v

The tests run on Linux and Windows with Python 3.10 and 3.13. They use made-up data and no outside service.

## License

MIT
