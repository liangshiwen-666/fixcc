"""Tests for :mod:`fixcc.tui`."""

from __future__ import annotations

import io
import unittest

from helpers import bootstrap

bootstrap()

from fixcc.model import Diagnostic, FixIt, SourceFile, Span
from fixcc.tui import AutoPolicy, Decision, Prompter, Turn


def make_turn(text: str = "finish") -> Turn:
    source = SourceFile("a.c", b"    int r = finish(x);\n")
    diagnostic = Diagnostic(
        kind="error",
        message=f"'{text}' undeclared; did you mean 'finish2'?",
        file="a.c",
        line=1,
        byte_column=13,
    )
    fixit = FixIt(span=Span("a.c", 1, 13, len(text)), text="finish2")
    return Turn(diagnostic=diagnostic, fixit=fixit, source=source)


def ask(answers: str, turn: Turn = None, policy: AutoPolicy = AutoPolicy.ASK):
    stdin = io.StringIO(answers)
    stdout = io.StringIO()
    prompter = Prompter(
        stdin=stdin, stdout=stdout, color=False, policy=policy, force_interactive=True
    )
    decision = prompter.ask(turn or make_turn(), 1, 1)
    return decision, prompter, stdout.getvalue()


class DecisionTest(unittest.TestCase):
    def test_yes_accepts(self):
        decision, _, _ = ask("y\n")
        self.assertIs(decision, Decision.ACCEPT)

    def test_empty_line_accepts(self):
        decision, _, _ = ask("\n")
        self.assertIs(decision, Decision.ACCEPT)

    def test_no_skips(self):
        decision, _, _ = ask("n\n")
        self.assertIs(decision, Decision.SKIP)

    def test_all_accepts_rest(self):
        decision, _, _ = ask("a\n")
        self.assertIs(decision, Decision.ACCEPT_ALL)

    def test_quit_stops(self):
        decision, _, _ = ask("q\n")
        self.assertIs(decision, Decision.QUIT)

    def test_eof_quits(self):
        decision, _, _ = ask("")
        self.assertIs(decision, Decision.QUIT)

    def test_unknown_choice_reprompts(self):
        decision, _, output = ask("x\ny\n")
        self.assertIs(decision, Decision.ACCEPT)
        self.assertIn("please answer", output)

    def test_help_is_not_a_decision(self):
        decision, _, output = ask("?\ny\n")
        self.assertIs(decision, Decision.ACCEPT)
        self.assertIn("apply this suggestion", output)


class CustomValueTest(unittest.TestCase):
    def test_edit_takes_the_typed_value(self):
        decision, prompter, _ = ask("e\nfinish3\n")
        self.assertIs(decision, Decision.CUSTOM)
        self.assertEqual(prompter.last_custom, "finish3")

    def test_invalid_value_is_rejected_then_reprompts(self):
        decision, prompter, output = ask("e\nbad value\nn\n")
        self.assertIs(decision, Decision.SKIP)
        self.assertIn("rejected", output)
        self.assertIsNone(prompter.last_custom)


class InsertionTest(unittest.TestCase):
    def test_edit_is_refused_for_an_insertion(self):
        source = SourceFile("a.c", b"int y = 1\n")
        diagnostic = Diagnostic("error", "expected ';'", "a.c", 1, 9)
        fixit = FixIt(span=Span("a.c", 1, 9, 0), text=";")
        turn = Turn(diagnostic=diagnostic, fixit=fixit, source=source)
        decision, prompter, output = ask("e\ny\n", turn=turn)
        self.assertIs(decision, Decision.ACCEPT)
        self.assertIn("inserts text", output)
        self.assertIsNone(prompter.last_custom)


class NonInteractiveTest(unittest.TestCase):
    def test_policy_yes_accepts_without_blocking(self):
        turn = make_turn()
        prompter = Prompter(stdin=io.StringIO(""), stdout=io.StringIO(), color=False,
                            policy=AutoPolicy.YES)
        self.assertFalse(prompter.interactive)
        self.assertIs(prompter.ask(turn, 1, 1), Decision.ACCEPT)

    def test_policy_no_skips_without_blocking(self):
        turn = make_turn()
        prompter = Prompter(stdin=io.StringIO(""), stdout=io.StringIO(), color=False,
                            policy=AutoPolicy.NO)
        self.assertIs(prompter.ask(turn, 1, 1), Decision.SKIP)


class RenderTest(unittest.TestCase):
    def test_output_shows_location_and_preview(self):
        _, _, output = ask("n\n")
        self.assertIn("a.c:1:13", output)
        self.assertIn("finish2", output)
        self.assertIn("[1/1] apply?", output)

    def test_insertion_fixit_is_described(self):
        source = SourceFile("a.c", b"int y = 1\n")
        diagnostic = Diagnostic("error", "expected ';'", "a.c", 1, 9)
        fixit = FixIt(span=Span("a.c", 1, 9, 0), text=";")
        turn = Turn(diagnostic=diagnostic, fixit=fixit, source=source)
        _, _, output = ask("n\n", turn=turn)
        self.assertIn("insert ';'", output)


if __name__ == "__main__":
    unittest.main()