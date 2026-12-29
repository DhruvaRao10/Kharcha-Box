import time
from collections import defaultdict, deque
from datetime import datetime

from .config import DAILY_TURN_CAP
from .money import IST

PER_MINUTE = 12


class Limiter:
    # lives in memory so it starts again from 0 if the server restarts
    def __init__(self, per_minute=PER_MINUTE, per_day=DAILY_TURN_CAP):
        self.per_minute, self.per_day = per_minute, per_day
        self.hits = defaultdict(deque)
        self.day, self.today = None, 0

    def check(self, ip):
        now, day = time.monotonic(), datetime.now(IST).date()
        if day != self.day:
            self.day, self.today = day, 0
        for key in [k for k, q in self.hits.items() if q[-1] <= now - 60]:
            del self.hits[key]
        recent = self.hits.get(ip, ())
        if sum(t > now - 60 for t in recent) >= self.per_minute:
            return "Too fast, give the box a minute"
        if self.today >= self.per_day:
            return "The box is done for today, come back tomorrow"
        self.today += 1
        self.hits[ip].append(now)
        while self.hits[ip][0] <= now - 60:
            self.hits[ip].popleft()
        return None


def client_ip(request):
    # render is behind cloudflare, x-forwarded-for can be faked
    return request.headers.get("cf-connecting-ip") or (request.client.host if request.client else "unknown")
