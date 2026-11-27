from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import unittest

from vibe_quiz.quiz import Quiz, QuizError


class QuizTests(unittest.TestCase):
    def setUp(self):
        self.quiz = Quiz()
        self.quiz.load("合成表", ["Q01", "Q02"])

    def test_waiting_blank_duplicate_and_stale(self):
        with self.assertRaises(QuizError):
            self.quiz.submit("A", 1, "搶先")
        self.quiz.advance("start", 1)
        with self.assertRaises(QuizError):
            self.quiz.submit("B", 1, "　")
        self.quiz.submit("A", 1, " 第一個答案 ")
        self.quiz.submit("A", 1, "第二個答案")
        self.quiz.advance("close", 1)
        self.quiz.advance("next", 1)
        self.quiz.advance("start", 2)
        with self.assertRaises(QuizError):
            self.quiz.submit("B", 1, "前一題")
        self.assertEqual(self.quiz.snapshot("teacher")["results"], [
            {"question": "Q01", "winner": "A", "answer": "第一個答案"},
        ])
        self.assertEqual(self.quiz.current.answers, {})

    def test_simultaneous_answers_keep_one_winner(self):
        self.quiz.advance("start", 1)
        barrier = Barrier(2, timeout=5)

        def submit(group):
            barrier.wait()
            self.quiz.submit(group, 1, group)

        with ThreadPoolExecutor(max_workers=2) as executor:
            list(executor.map(submit, ("A", "B")))
        self.quiz.advance("close", 1)
        self.assertEqual(set(self.quiz.current.answers), {"A", "B"})
        result, = self.quiz.snapshot("teacher")["results"]
        self.assertEqual(result["winner"], next(iter(self.quiz.current.answers)))
        self.assertEqual(result["answer"], result["winner"])

    def test_close_and_submit_share_order(self):
        self.quiz.advance("start", 1)
        barrier = Barrier(2, timeout=5)

        def close():
            barrier.wait()
            self.quiz.advance("close", 1)

        def submit():
            barrier.wait()
            try:
                self.quiz.submit("A", 1, "答案")
            except QuizError:
                return False
            return True

        with ThreadPoolExecutor(max_workers=2) as executor:
            closed, submitted = executor.submit(close), executor.submit(submit)
            closed.result(timeout=5)
            accepted = submitted.result(timeout=5)
        result, = self.quiz.snapshot("B")["results"]
        self.assertEqual(result["winner"], "A" if accepted else None)
