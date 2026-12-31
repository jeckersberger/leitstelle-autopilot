"""
Several logged-in browsers that work on different missions at the same time.

The extra browsers take over the session cookies of the main browser (no extra login).
Each mission is handed to exactly one browser per cycle, so nothing is alarmed twice.

Every browser costs memory and processor time even while it only shows a page. So the extra ones start when there is
enough to do, leave the game's page after their share and are closed when they were not needed for a while.
"""
import math
import time
from concurrent.futures import ThreadPoolExecutor

from . import control
from .utils import BASE_URL

MISSIONS_PER_BROWSER = 3  # another browser starts only for more than that
CLOSE_AFTER = 600         # seconds an extra browser may be unused
EMPTY_PAGE = "about:blank"


def share_session(source, target):
    """Copies the game cookies of `source` into `target` and opens the game with them."""
    target.get(BASE_URL + "/404")  # cookies can only be set for the domain that is open
    for cookie in source.get_cookies():
        cookie.pop("sameSite", None)
        cookie.pop("expiry", None)
        try:
            target.add_cookie(cookie)
        except Exception:
            pass
    target.get(BASE_URL)


def split(items, parts):
    """Round-robin split: the best-ranked missions are spread over all browsers."""
    return [items[i::parts] for i in range(parts)]


class WorkerPool:
    """The browsers open now (the main one first), at most `count`, and one thread for each of them."""
    def __init__(self, main_browser, make_browser, count):
        self.browsers = [main_browser]
        self.make_browser, self.count = make_browser, max(1, count)
        self.used = []  # per extra browser: when it last had missions
        self.executor = ThreadPoolExecutor(max_workers=self.count, thread_name_prefix="mission")

    def __len__(self):
        """Browsers that can work at the same time, open or not."""
        return self.count

    def _adjust(self, missions):
        """Opens the browsers this many missions need, closes the ones unused for long; returns how many work now."""
        wanted = min(self.count, max(1, math.ceil(missions / MISSIONS_PER_BROWSER)))
        while len(self.browsers) < wanted:
            extra = None
            try:
                extra = self.make_browser()
                share_session(self.browsers[0], extra)
            except Exception as e:
                print(f"Extra browser could not be started: {e}")
                self._quit(extra)
                break
            self.browsers.append(extra)
            self.used.append(time.time())
        working = min(wanted, len(self.browsers))
        self.used[:working - 1] = [time.time()] * (working - 1)
        while self.used and time.time() - self.used[-1] > CLOSE_AFTER:
            self.used.pop()
            self._quit(self.browsers.pop())
        return working

    @staticmethod
    def _quit(browser):
        try:
            if browser:
                browser.quit()
        except Exception:
            pass

    def process(self, missions):
        """Processes missions in parallel; returns [(mission, status)] in input order of each chunk."""
        def run(browser, chunk):
            """Works off one browser's share, one mission after the other."""
            results = []
            for mission in chunk:
                if control.stop_requested.is_set():  # the player waits for the bot to end
                    break
                mission.browser = browser
                results.append((mission, mission.process()))
            if browser is not self.browsers[0]:  # the main one opens the mission list next
                try:
                    browser.get(EMPTY_PAGE)
                except Exception as e:  # check_browsers() notices a dead one
                    print(f"Extra browser does not answer: {type(e).__name__}")
            return results

        chunks = split(missions, self._adjust(len(missions)))
        futures = [self.executor.submit(run, b, c) for b, c in zip(self.browsers, chunks) if c]
        return [pair for f in futures for pair in f.result()]

    def close(self):
        """Closes the extra browsers."""
        self.executor.shutdown(wait=False)
        for browser in self.browsers[1:]:  # the main browser is closed by its owner
            self._quit(browser)
