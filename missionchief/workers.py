"""
Several missions at the same time, but only one browser: the missions are read and alarmed over HTTP (direct_page.py).
Where that is not enough, the mission is done in the main browser instead, one after the other.

Each mission is handed out exactly once per cycle, the most urgent ones first, so nothing is alarmed twice.
"""
import threading
from concurrent.futures import ThreadPoolExecutor

from . import control
from .direct_page import DirectPage, Session
from .utils import NeedsChrome

PER_BROWSER = 2  # missions at the same time for each of the former browsers (`parallel_browsers` in the config)


class WorkerPool:
    """`count` as set by the player: so many times the missions of one cycle, PER_BROWSER times as many at once."""
    def __init__(self, browser, count):
        self.browser, self.count = browser, max(1, count)
        self.browser_lock = threading.Lock()
        threads = self.count * PER_BROWSER
        self.session = Session(threads)
        self.executor = ThreadPoolExecutor(max_workers=threads, thread_name_prefix="mission")

    def __len__(self):
        return self.count

    def _run(self, mission):
        """(mission, status), None if the player waits for the bot to end."""
        if control.stop_requested.is_set():
            return None
        try:
            page = mission.browser = DirectPage(self.session)
            return mission, mission.process()
        except NeedsChrome as e:
            print(f"   mission {mission.id} in Chrome: {e}")
        finally:
            page.close()  # a page takes several MB, and the missions stay for hours
            mission.browser = None
        with self.browser_lock:
            mission.browser = self.browser
            return mission, mission.process()

    def process(self, missions):
        """Works off the missions in parallel; returns [(mission, status)]."""
        if not missions:
            return []
        self.session.take_over(self.browser)
        return [result for result in self.executor.map(self._run, missions) if result]

    def close(self):
        self.executor.shutdown(wait=False)
