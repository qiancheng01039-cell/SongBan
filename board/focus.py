"""专注规则只接收经过校验的观察。计时使用采集时的单调时钟。"""
import math
from uuid import uuid4

POSES = {"sitting", "standing", "away", "unknown"}
ACTIONS = {"reading", "writing", "computer", "phone", "drink", "unknown"}
BOOKS = {"open", "closed", "unknown"}
UNKNOWN = ("unknown", "unknown", "unknown")
MAX_GAP = 12


class Focus:
    def __init__(self, emit, threshold=2400, delay=180):
        self.emit = emit
        self.threshold = threshold
        self.delay = delay
        self.mode = "idle"
        self.session = ""
        self.task = ""
        self.generation = 0
        self.clear()

    def clear(self):
        self.elapsed = 0.0
        self.running_since = None
        self.streak_pose = self.pose = self.action = self.book = "unknown"
        self.previous = UNKNOWN
        self.last = None
        self.duration = self.pending = 0
        self.alerted = self.ringing = False
        self.open_seen = False
        self.deadline = None
        self.promise = self.proposal = ""
        self.last_drink = -math.inf

    def event(self, kind, seconds=0):
        self.emit(dict(session=self.session, task=self.task, kind=kind, pose=self.pose,
                       activity=self.action, seconds=round(seconds, 3)))

    def flush(self):
        if self.pending > 0:
            self.event("interval", self.pending)
            self.pending = 0

    def command(self, op, now, task=""):
        if op == "start" and self.mode == "idle":
            self.clear()
            self.session = uuid4().hex
            self.task = task.strip()[:48] or "自主学习"
            self.mode = "running"
        elif op == "resume" and self.mode == "paused":
            self.mode = "running"
        elif op in ("end", "complete", "pause") and self.mode != "idle":
            if op == "pause" and self.mode != "running":
                raise ValueError("already paused")
            self.flush()
            if self.deadline:
                self.cancel()
            self.mode = "paused" if op == "pause" else "idle"
        elif op in ("book", "later", "dismiss") and self.mode == "running" and self.ringing:
            self.ringing = False
            self.proposal = ""
            if op != "dismiss":
                self.deadline = now + self.delay
                self.promise = op
                self.open_seen = self.book == "open"
        else:
            raise ValueError("invalid transition")
        self.event(op)
        if op in ("start", "resume", "end", "complete", "pause"):
            if self.mode == "running":
                self.running_since = now
            elif self.running_since is not None:
                self.elapsed += now - self.running_since
                self.running_since = None
            self.generation += 1
            self.last = None
            self.previous = UNKNOWN
            if self.mode == "idle":
                self.clear()
                self.task = self.session = ""

    def cancel(self):
        self.event("cancel")
        self.deadline = None
        self.promise = ""

    def ring(self, reason):
        self.flush()
        self.alerted = self.ringing = True
        self.proposal = self.promise = ""
        self.deadline = None
        self.event(reason)

    def tick(self, now):
        if self.mode != "running":
            return
        if self.last is not None and now - self.last > MAX_GAP:
            self.unknown()
        if self.deadline is not None and now >= self.deadline:
            self.ring("deadline")

    def unknown(self):
        self.flush()
        if self.pose != "unknown":
            self.event("uncertain")
        self.pose = self.action = self.book = "unknown"
        self.previous = UNKNOWN
        self.last = None

    def observe(self, sample, now):
        if self.mode != "running" or (self.last is not None and now <= self.last):
            return
        self.tick(now)
        pose, action, book = sample
        if pose == "unknown":
            self.unknown()
            return
        first_pose, first_action, first_book = self.previous
        elapsed = 0 if self.last is None else now - self.last
        self.previous, self.last = sample, now
        self.book = book if book == first_book else "unknown"
        if pose != first_pose:
            return
        if self.pose != pose:
            self.flush()
            if self.streak_pose != pose:
                if self.deadline:
                    self.cancel()
                self.duration = 0
                self.alerted = self.ringing = False
                self.proposal = ""
            self.pose = self.streak_pose = pose
            self.action = "unknown"
            self.event("pose")
        if pose == "away":
            return
        confirmed = action if action == first_action else "unknown"
        if self.action != confirmed:
            self.flush()
            self.action = confirmed
            if confirmed == "drink" and now - self.last_drink >= 60:
                self.event("drink")
                self.last_drink = now
        self.duration += elapsed
        self.pending += elapsed
        if self.pending >= 30:
            self.flush()
        if not self.alerted and self.duration >= self.threshold:
            self.ring("remind")
        elif self.promise == "book":
            if self.book == "open":
                self.open_seen = True
            elif self.open_seen and self.book == "closed":
                self.ring("book_closed")

    def status(self, now):
        confirmed = self.pose if self.previous[0] == self.pose else "unknown"
        elapsed = self.elapsed
        if self.running_since is not None:
            elapsed += max(0, now - self.running_since)
        return dict(mode=self.mode, task=self.task, session=self.session, pose=confirmed,
                    activity=self.action if confirmed != "unknown" else "unknown",
                    elapsed=int(elapsed), seconds=int(self.duration), threshold=self.threshold, ringing=self.ringing,
                    promise=self.promise, proposal=self.proposal,
                    remaining=max(0, math.ceil(self.deadline - now)) if self.deadline else 0)
