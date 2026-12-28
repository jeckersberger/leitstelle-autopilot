"""
Several logged-in browsers that work on different missions at the same time.

The extra browsers take over the session cookies of the main browser (no extra login).
Each mission is handed to exactly one browser per cycle, so nothing is alarmed twice.
"""
from concurrent.futures import ThreadPoolExecutor

from . import control
from .utils import BASE_URL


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
    """The browsers and one thread for each of them."""
    def __init__(self, browsers):
        self.browsers = list(browsers)
        self.executor = ThreadPoolExecutor(max_workers=len(self.browsers), thread_name_prefix="mission")

    @classmethod
    def create(cls, main_browser, make_browser, count):
        """count = total number of browsers including the main one."""
        browsers = [main_browser]
        for _ in range(max(0, count - 1)):
            try:
                extra = make_browser()
                share_session(main_browser, extra)
                browsers.append(extra)
            except Exception as e:
                print(f"Extra browser could not be started: {e}")
        return cls(browsers)

    def __len__(self):
        return len(self.browsers)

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
            return results

        chunks = split(missions, len(self.browsers))
        futures = [self.executor.submit(run, b, c) for b, c in zip(self.browsers, chunks) if c]
        return [pair for f in futures for pair in f.result()]

    def close(self):
        """Closes the extra browsers."""
        self.executor.shutdown(wait=False)
        for browser in self.browsers[1:]:  # the main browser is closed by its owner
            try:
                browser.quit()
            except Exception:
                pass
