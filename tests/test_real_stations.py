import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from missionchief import activity, placement, real_stations
from tests.test_vehicle_buyer import station

FIRE = {"tags": {"amenity": "fire_station", "name": "Freiwillige Feuerwehr  Musterdorf"}, "lat": 53.501, "lon": 10.001}


class ParseTest(unittest.TestCase):
    def test_kinds(self):
        for tags, kind in (({"amenity": "fire_station", "name": "FF A"}, 0), ({"amenity": "fire_station"}, None),
                           ({"amenity": "police", "name": "Polizeirevier 3"}, 6), ({"amenity": "police", "name": "Autobahnpolizei"}, 29),
                           ({"amenity": "police", "name": "Museum der Polizei"}, None), ({"name": "THW Hamburg"}, 9),
                           ({"emergency": "ambulance_station", "name": "Rettungswache 5"}, 2), ({"name": "DLRG Elbe"}, 15),
                           ({"emergency": "air_rescue_service", "name": "Station Nürnberg"}, 5), ({"name": "ADAC Luftrettungsstation Bayreuth"}, 5),
                           ({"emergency": "landing_site", "name": "Landeplatz für Rettungshubschrauber"}, None),
                           ({"name": "Malteser Kleiderkammer"}, None), ({"name": "BRK Seniorenheim"}, None),
                           ({"amenity": "police", "name": "Polizei Volksfestwache"}, None),
                           ({"amenity": "hospital", "name": "Klinikum Forchheim"}, 4), ({"amenity": "hospital"}, None),
                           ({"amenity": "hospital", "name": "Rehaklinik am See"}, None)):
            self.assertEqual(real_stations.building_type(tags), kind, tags)

    def test_names(self):
        self.assertEqual(real_stations.parse([FIRE])[0]["name"], "FF Musterdorf")
        self.assertEqual(real_stations.station_name({"name": "Feuerwehrhaus", "addr:city": "Ulm"}), "Feuerwehrhaus Ulm")


class LoadTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "real.json"
        self.town = [station(1, 0, 0, lat=53.5, lng=10.25)]  # on the edge of two tiles, far from the author's region

    def test_every_player_gets_the_own_region_once(self):
        self.assertEqual(real_stations.tiles_for(self.town), ["106_20", "107_20"])
        with mock.patch.object(real_stations, "fetch", return_value=real_stations.parse([FIRE])) as fetch:
            self.assertEqual(len(real_stations.load(self.town, self.path)), 1)  # both tiles contain it
            real_stations.load(self.town, self.path)
            self.assertEqual(fetch.call_count, 2)

    def test_tiles_from_before_the_hospitals_are_fetched_again(self):
        old = {"ts": time.time(), "stations": real_stations.parse([FIRE])}
        self.path.write_text(json.dumps({"106_20": old, "107_20": old}), encoding="utf-8")
        with mock.patch.object(real_stations, "fetch", return_value=[]) as fetch:
            real_stations.load(self.town, self.path)
            real_stations.load(self.town, self.path)
        self.assertEqual(fetch.call_count, 2)

    def test_larger_belt_needs_more_tiles(self):
        with mock.patch.object(placement, "belt_km", 30):
            self.assertGreater(len(real_stations.tiles_for(self.town)), 2)

    def test_service_down(self):
        with mock.patch.object(real_stations, "fetch", side_effect=OSError("x")), mock.patch.object(activity, "log") as log:
            self.assertIsNone(real_stations.load(self.town, self.path))
            log.assert_called_once()
            old = {"ts": time.time() - 2 * real_stations.MAX_AGE, "stations": real_stations.parse([FIRE])}
            self.path.write_text(json.dumps({"106_20": old, "107_20": old}), encoding="utf-8")
            self.assertEqual(len(real_stations.load(self.town, self.path)), 1)


if __name__ == "__main__":
    unittest.main()
