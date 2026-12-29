"""A circuit breaker between the page's server and the agent.

When half of the last 20 messages failed, the agent is left alone for 10 seconds and people
hear so at once, in place of waiting two minutes each. Then one message tries it again.

Author: Animesh Kumar Dubey
"""

import time
from collections import deque
from collections.abc import Callable


class Breaker:
    def __init__(
        self,
        window: int = 20,
        enough: int = 10,
        rest_s: float = 10.0,
        now: Callable[[], float] = time.monotonic,
    ) -> None:
        self._results: deque[bool] = deque(maxlen=window)
        self._enough = enough
        self._rest_s = rest_s
        self._now = now
        self._closed_until = float("-inf")  # no message goes through before this
        self._trying = False

    def lets_through(self) -> bool:
        """Every True must be followed by one ``done``."""
        if self._now() < self._closed_until or self._trying:
            return False
        # The first message after a rest is a try: the others wait for how it ends.
        self._trying = self._closed_until > float("-inf")
        return True

    def done(self, well: bool) -> None:
        if self._trying:
            self._trying = False
            self._results.clear()
            self._closed_until = float("-inf") if well else self._now() + self._rest_s
            return
        self._results.append(well)
        failed = self._results.count(False)
        if len(self._results) >= self._enough and failed * 2 >= len(self._results):
            self._closed_until = self._now() + self._rest_s
