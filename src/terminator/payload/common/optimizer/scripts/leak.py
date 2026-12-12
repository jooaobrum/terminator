"""core.leak (criterion 35): a research query must not carry case text out of the company.

A query leaks when it contains any run of 8 consecutive words of a case's question or expected facts
(case, punctuation and spacing ignored). `ledger.py research-query` is the gate every outbound query passes.
"""
import re

RUN = 8
WORD = re.compile(r"[^\W_]+", re.UNICODE)


def words(text: str) -> list:
    return WORD.findall(str(text).casefold())


def case_runs(cases: list, n: int = RUN) -> set:
    runs = set()
    for case in cases:
        texts = [case.get("question", "")] + [str(f) for f in case.get("expected_facts", []) or []]
        for text in texts:
            w = words(text)
            runs.update(tuple(w[i:i + n]) for i in range(len(w) - n + 1))
    return runs


def leaked(query: str, cases: list, n: int = RUN) -> str:
    """The first 8-word run of case text found in the query, or '' when it is clean."""
    w = words(query)
    runs = case_runs(cases, n)
    for i in range(len(w) - n + 1):
        if tuple(w[i:i + n]) in runs:
            return " ".join(w[i:i + n])
    return ""
