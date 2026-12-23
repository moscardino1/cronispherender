"""Toronto windows for the first Reel and the separately staged five-Reel plan."""
from dataclasses import dataclass
from datetime import datetime, time, timedelta

from tools.publishing_window import CUTOFF, TZ


@dataclass(frozen=True)
class Cadence:
    opens: time
    cap: int
    gap: timedelta
    targets: tuple[time, ...] = ()
    lead: timedelta = timedelta()
    late: timedelta = timedelta()

    def allowed(self, now):
        local = now.astimezone(TZ)
        return self.opens <= local.time() < CUTOFF

    def next_eligible(self, now, receipts):
        """Receipts include direct Reels and are already deduplicated by media ID."""
        local = now.astimezone(TZ)
        today = sum(stamp.astimezone(TZ).date() == local.date() for stamp in receipts)
        if today >= self.cap:
            return None
        due = max([local, datetime.combine(local.date(), self.opens, tzinfo=TZ),
                   *(stamp.astimezone(TZ) + self.gap for stamp in receipts)])
        return due if due.date() == local.date() and self.allowed(due) else None

    def planned_send(self, target, ready, receipts):
        """Test a target range without scheduling or launching any job."""
        candidate = self.next_eligible(max(target, ready), receipts)
        return candidate if candidate is not None and candidate <= target + self.late else None


PILOT = Cadence(time(9), 3, timedelta(minutes=120))
FIVE_STAGED = Cadence(
    time(7), 5, timedelta(minutes=80),
    (time(7), time(11, 30), time(15, 30), time(17), time(20)),
    timedelta(minutes=30), timedelta(minutes=10),
)
