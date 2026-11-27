from dataclasses import dataclass, field
from threading import Condition
from time import monotonic


class QuizError(Exception):
    def __init__(self, message, status=400, **details):
        super().__init__(message)
        self.status = status
        self.details = details


@dataclass
class Round:
    question: str
    number: int
    phase: str = "waiting"
    answers: dict[str, str | list[str]] = field(default_factory=dict)
    details: object = None
    opened: float = 0
    closed: float = 0
    rejected: set = field(default_factory=set)
    elapsed: dict = field(default_factory=dict)
    submission_ids: dict = field(default_factory=dict)
    accepted: str | None = None

    def submissions(self):
        first_elapsed = next(iter(self.elapsed.values()), 0)
        return [
            {"rank": rank, "group": group, "answers": answer, "elapsed": self.elapsed[group],
             "behindFirstMs": self.elapsed[group] - first_elapsed,
             "status": "accepted" if group == self.accepted else "rejected" if group in self.rejected
             else "unjudged" if self.phase == "closed" else "pending"}
            for rank, (group, answer) in enumerate(self.answers.items(), start=1)
        ]

    def result(self):
        if self.phase != "closed":
            return None
        winner = self.accepted if self.details else next(iter(self.answers), None)
        result = {"question": self.question, "winner": winner, "answer": self.answers.get(winner)}
        if self.details:
            result["count"] = len(self.answers)
        return result


class Quiz:
    def __init__(self):
        self.changed = Condition()
        self.source = None
        self.rounds = []
        self.index = 0
        self.serial = 0
        self.group_count = 0
        self.members = {}

    def public_activity(self):
        with self.changed:
            counts = [0] * self.group_count
            for group in self.members.values():
                counts[int(group) - 1] += 1
            return {
                "groups": counts, "phase": self.current.phase if self.current else "waiting",
                "total": len(self.rounds),
                "finished": bool(self.current and self.current.phase == "closed" and self.index + 1 == len(self.rounds)),
            }

    def configure(self, count):
        with self.changed:
            if type(count) is not int or not 2 <= count <= 20:
                raise QuizError("組數必須是 2 到 20 之間的整數。")
            if not self.current or self.index or self.current.phase != "waiting":
                raise QuizError("只能在第一題開放前設定組數。", 409)
            if any(int(group) > count for group in self.members.values()):
                raise QuizError("新組數不能少於目前已有組員的最大組別。", 409)
            self.group_count = count
            self.changed.notify_all()

    def join(self, token, group):
        with self.changed:
            if not self.group_count or type(group) is not int or not 1 <= group <= self.group_count:
                raise QuizError("請選擇目前活動的組別。")
            label = str(group)
            previous = self.members.get(token)
            if not previous and self.current.phase == "closed" and self.index + 1 == len(self.rounds):
                raise QuizError("這一輪活動已結束。", 409)
            if previous and previous != label and (self.index or self.current.phase != "waiting"):
                raise QuizError(f"第 1 題開放後不能換組，你在第 {previous} 組。", 409)
            self.members[token] = label
            self.changed.notify_all()
            return label

    @property
    def current(self):
        return self.rounds[self.index] if self.rounds else None

    def load(self, source, questions, details=None):
        with self.changed:
            if self.current and self.current.phase == "open":
                raise QuizError("請先結束目前題目。", 409)
            self.source = source
            self.group_count = 0
            self.members.clear()
            self.rounds = [
                Round(question, self.serial + index,
                      details=details[index - 1] if details else None)
                for index, question in enumerate(questions, start=1)
            ]
            self.serial += len(self.rounds)
            self.index = 0
            self.changed.notify_all()

    def advance(self, action, number):
        with self.changed:
            round_ = self.current
            required = {"start": "waiting", "close": "open", "next": "closed"}
            if (round_ and round_.details and type(number) is int and number == round_.number
                and (action, round_.phase) in {("start", "open"), ("close", "closed")}):
                return
            if not round_ or type(number) is not int or round_.number != number or round_.phase != required[action]:
                raise QuizError("題目或階段已變更，請確認畫面後再操作。", 409)
            if action == "next":
                if self.index + 1 == len(self.rounds):
                    raise QuizError("已是最後一題。", 409)
                self.index += 1
                if self.current.details:
                    self.current.phase = "open"
                    self.current.opened = monotonic()
            else:
                round_.phase = "open" if action == "start" else "closed"
                if action == "start":
                    round_.opened = monotonic()
                else:
                    round_.closed = monotonic()
            self.changed.notify_all()

    def judge(self, number, group, accept):
        with self.changed:
            round_ = self.current
            if not round_ or not round_.details or type(number) is not int or round_.number != number or round_.phase != "open":
                raise QuizError("這一題目前不能判定。", 409)
            pending = next((name for name in round_.answers if name not in round_.rejected), None)
            if not pending or pending != group or type(accept) is not bool:
                raise QuizError("只能判定最早一筆待判定的答案。", 409)
            if accept:
                round_.accepted = group
                round_.phase = "closed"
                round_.closed = monotonic()
            else:
                round_.rejected.add(group)
            self.changed.notify_all()

    def submit(self, group, number, answer, submission_id=None):
        with self.changed:
            round_ = self.current
            if submission_id is not None:
                if not isinstance(submission_id, str) or not 1 <= len(submission_id) <= 100:
                    raise QuizError("送出識別碼格式錯誤。")
                if type(number) is int:
                    previous = next((item for item in self.rounds if item.number == number), None)
                    if previous and previous.submission_ids.get(group) == submission_id:
                        return
            if not round_ or type(number) is not int or round_.number != number or round_.phase != "open":
                raise QuizError("這一題目前不接受送答。", 409)
            if group in round_.answers:
                if round_.details:
                    raise QuizError("本組已送出此題。", 409)
                return
            if round_.details:
                if not isinstance(answer, list) or len(answer) != len(round_.details.blanks):
                    raise QuizError("每一格都填才能送出。")
                if any(not isinstance(text, str) or not text.strip() for text in answer):
                    raise QuizError("每一格都填才能送出。")
                if any(len(text.strip()) > 200 for text in answer):
                    raise QuizError("每一格最多 200 字。")
                answer = [text.strip() for text in answer]
                round_.elapsed[group] = round((monotonic() - round_.opened) * 1000)
                if submission_id is not None:
                    round_.submission_ids[group] = submission_id
            elif not isinstance(answer, str) or not answer.strip() or len(answer.strip()) > 5000:
                raise QuizError("請輸入 1 至 5000 字的答案。")
            else:
                answer = answer.strip()
            round_.answers[group] = answer
            self.changed.notify_all()

    def snapshot(self, role):
        with self.changed:
            round_ = self.current
            state = {
                "role": role,
                "round": round_.number if round_ else None,
                "question": round_.question if round_ else None,
                "phase": round_.phase if round_ else "waiting",
                "submitted": bool(round_ and role in round_.answers),
                "results": [item.result() for item in self.rounds if item.phase == "closed"],
            }
            if role == "teacher":
                state["questions"] = [item.question for item in self.rounds]
                state["has_next"] = self.index + 1 < len(self.rounds)
                if self.group_count:
                    state["activity"] = self.public_activity()
            if round_ and round_.details:
                finished = self.index + 1 == len(self.rounds) and round_.phase == "closed"
                state["finished"] = finished
                state["question_detail"] = {"text": round_.details.text, "blanks": len(round_.details.blanks)}
                if role == "teacher":
                    state["submissions"] = round_.submissions()
                elif role in round_.answers:
                    state["own_submission"] = {
                        "answers": round_.answers[role], "rejected": role in round_.rejected,
                    }
                if finished:
                    for result, item in zip(state["results"], self.rounds):
                        result["submissions"] = item.submissions()
                elif role != "teacher":
                    for result, item in zip(state["results"], self.rounds):
                        if role in item.answers:
                            result["ownAnswer"] = item.answers[role]
            return state

    def updates(self, role, authorized, *, public=False):
        previous = None
        while True:
            with self.changed:
                deadline = monotonic() + 15
                while authorized():
                    state = self.public_activity() if public else self.snapshot(role)
                    if state != previous:
                        previous = state
                        break
                    remaining = deadline - monotonic()
                    if remaining <= 0:
                        state = None
                        break
                    self.changed.wait(remaining)
                else:
                    return
            yield state
