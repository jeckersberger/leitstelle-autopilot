"""
How far vehicles go for missions of the alliance. A vehicle that drives half an hour for a small share of the pay is
missing at home, above all in a small account with one or two fire engines. Mountain rescue and helicopters may go
twice as far (utils.FAR_FACTOR): there are few of them. Own missions have no limit: nobody else comes.
"""
import time

from .alliance_missions import JOIN_WITH
from .placement import _km

MAX_KM = 20        # straight line, as the game shows it
MAX_KM_SMALL = 10
SMALL_FLEET = 100  # vehicles
REFRESH = 1800     # seconds until the stations are read again


def limit(vehicles):
    return MAX_KM_SMALL if len(vehicles) < SMALL_FLEET else MAX_KM


class Travel:
    """Knows where the stations with fire engines are and how far each alliance mission is from them."""
    def __init__(self, api):
        self.api = api
        self.places, self.read_at = {}, 0  # building id -> (lat, lng)

    def update(self, missions, vehicles):
        """Sets `km` (to the nearest station that can take part) and `max_km` of the alliance missions."""
        if time.time() - self.read_at > REFRESH:
            self.places = {b["id"]: (b["latitude"], b["longitude"]) for b in self.api.buildings()}
            self.read_at = time.time()
        used = {v.get("building_id") for v in vehicles if v["vehicle_type"] in JOIN_WITH}
        places = [self.places[i] for i in used if i in self.places]
        for m in missions:
            if m.alliance and m.position and places:
                m.max_km = limit(vehicles)
                m.km = min(_km(*m.position, *p) for p in places)


def too_far(mission):
    return bool(mission.alliance and mission.km is not None and mission.km > mission.max_km)
