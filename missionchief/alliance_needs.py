"""
Vehicle kinds the player is short of for event and alliance missions.

Own missions add up: ten missions that lack a vehicle need ten of them. The alliance shares its missions, so
here only one of them has to be served: what counts is how many vehicles of a kind a single mission needs
beyond those the player owns, and only if several missions ask for that many.
"""
from .paths import ALLIANCE_NEEDS_FILE
from .recall import MASS_NEED
from .shortage_tracker import ShortageTracker, group_by_vehicle_type

MIN_MISSIONS = 2  # a single exotic mission is no reason to buy
KEY = "alliance"


def gaps(needs, owned, captions):
    """
    needs: [{label: (ids, amount)}], one entry per mission; owned: {vehicle type: number}.
    {label: (ids, vehicles to buy)}; mass needs (more than MASS_NEED of a kind) are left to the whole alliance.
    """
    wanted = {}
    for mission in needs:
        for label, (ids, amount) in group_by_vehicle_type(mission, captions).items():
            if amount <= MASS_NEED:
                entry = wanted.setdefault(label, ([], []))
                entry[0].extend(i for i in ids if i not in entry[0])
                entry[1].append(amount)
    result = {}
    for label, (ids, amounts) in wanted.items():
        if len(amounts) >= MIN_MISSIONS:
            gap = sorted(amounts, reverse=True)[MIN_MISSIONS - 1] - sum(owned.get(i, 0) for i in ids)
            if gap > 0:
                result[label] = (ids, gap)
    return result


class AllianceNeeds:
    """Measures these gaps over the same time window as the own shortages."""
    def __init__(self, path=ALLIANCE_NEEDS_FILE, captions=None):
        self.tracker = ShortageTracker(path, captions=captions)

    def sample(self, needs, owned, now=None):
        """Call once per cycle; owned None = fleet unknown, then nothing is measured."""
        if owned is None:
            return
        self.tracker.report(KEY, gaps(needs, owned, self.tracker.captions))
        self.tracker.sample(now)
        self.tracker.save()

    def demand(self):
        return self.tracker.demand()


def with_own(own, alliance):
    """Purchase list {label: (ids, amount)}: own shortages first, a kind short in both counts once."""
    result = {label: (ids, max(amount, alliance.get(label, (ids, 0))[1])) for label, (ids, amount) in own.items()}
    return result | {label: need for label, need in alliance.items() if label not in own}
