"""
Measures how many vehicles of a kind are missing at the same time.

Each mission check reports what could not be sent (label -> type ids, amount).
Per cycle the open shortfalls of all missions are summed; the tracker keeps the
peak of that sum over a sliding window. That peak is the number of additional
vehicles (or trained crews) that would have removed the bottleneck.
"""
import json
import time

from .paths import SHORTAGES_FILE, VEHICLES_FILE

SHORTAGE_FILE = SHORTAGES_FILE
WINDOW_SECONDS = 6 * 3600


def load_captions(path=VEHICLES_FILE):
    """{vehicle type id: caption}, {} if the master data cannot be read."""
    try:
        with open(path, "r", encoding="utf-8") as file:
            return {int(k): v["caption"] for k, v in json.load(file).items()}
    except (OSError, ValueError, KeyError):
        return {}


def group_by_vehicle_type(unmet, captions):
    """
    Mission texts name the same need differently ("FuStW", "Funkstreifenwagen",
    "Funkstreifenwagen oder Polizeimotorräder", ...). Group by the main vehicle type
    (first id) and use its caption, so one kind of vehicle is counted once.
    """
    merged = {}
    for label, (ids, amount) in unmet.items():
        if amount <= 0:
            continue
        ids = list(ids)
        name = captions.get(ids[0], " ".join(label.split())) if ids else " ".join(label.split())
        entry = merged.setdefault(name, [ids, 0])
        entry[0] = sorted(set(entry[0]) | set(ids), key=(ids + entry[0]).index)
        entry[1] += amount
    return {name: (ids, amount) for name, (ids, amount) in merged.items()}


class ShortageTracker:
    """Collects the open shortfalls per mission and samples their sum once per cycle."""
    def __init__(self, path=SHORTAGE_FILE, window=WINDOW_SECONDS, captions=None):
        self.path = path
        self.window = window
        self.captions = load_captions() if captions is None else captions
        self.open = {}  # mission id -> {label: (ids, unmet)}
        self.history = self._load()  # label -> {"ids": [...], "samples": [[ts, total], ...]}

    def _load(self):
        """Samples of earlier runs, so a restart does not lose the measurement."""
        try:
            with open(self.path, "r", encoding="utf-8") as file:
                history = json.load(file)
        except (FileNotFoundError, ValueError):
            return {}
        # older files were keyed by the mission text; keep only entries already keyed by type name
        names = set(self.captions.values())
        return {k: v for k, v in history.items() if not names or k in names}

    def save(self):
        with open(self.path, "w", encoding="utf-8") as file:
            json.dump(self.history, file, ensure_ascii=False)

    def report(self, mission_id, unmet):
        """unmet: {label: (ids, amount)} for one mission (empty dict = nothing missing)."""
        self.open[mission_id] = group_by_vehicle_type(unmet, self.captions)

    def forget(self, mission_ids):
        for mid in mission_ids:
            self.open.pop(mid, None)

    def sample(self, now=None):
        """Call once per cycle: records the current concurrent shortfall per label."""
        now = now or time.time()
        totals = {}
        for needs in self.open.values():
            for label, (ids, amount) in needs.items():
                entry = totals.setdefault(label, [list(ids), 0])
                entry[0] += [i for i in ids if i not in entry[0]]
                entry[1] += amount
        for label, (ids, total) in totals.items():
            item = self.history.setdefault(label, {"ids": ids, "samples": []})
            item["ids"] = ids
            item["samples"].append([now, total])
        for label, item in list(self.history.items()):
            item["samples"] = [s for s in item["samples"] if now - s[0] <= self.window]
            if label not in totals:
                item["samples"].append([now, 0])
            if not any(total for _, total in item["samples"]):
                del self.history[label]
        return totals

    def demand(self, share=0.9):
        """
        label -> (ids, vehicles that would have been enough `share` of the time), biggest first.
        Unlike the peak, a single mass casualty incident does not dominate this number.
        """
        result = {}
        for label, item in self.history.items():
            values = sorted(t for _, t in item["samples"])
            if values:
                value = values[min(len(values) - 1, int(share * len(values)))]
                if value > 0:
                    result[label] = (item["ids"], value)
        return dict(sorted(result.items(), key=lambda kv: -kv[1][1]))

    def peaks(self):
        """label -> (ids, peak concurrent shortfall in the window), biggest first."""
        result = {label: (item["ids"], max(t for _, t in item["samples"]))
                  for label, item in self.history.items() if item["samples"]}
        return dict(sorted(result.items(), key=lambda kv: -kv[1][1]))
