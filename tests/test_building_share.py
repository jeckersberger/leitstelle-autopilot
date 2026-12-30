import tempfile
import unittest
from pathlib import Path
from unittest import mock

from missionchief import building_share
from missionchief.station_builder import StationBuilder

SHARED = '<a class="btn btn-danger" href="/buildings/{0}/alliance">Notaufnahme nicht im Verband freigeben</a>'
OPEN = '<a class="btn btn-success" href="/buildings/{0}/alliance">Notaufnahme im Verband freigeben</a>'


def building(number, kind=4, shared=False, percent=None, extensions=()):
    return {"id": number, "building_type": kind, "caption": f"B{number}", "is_alliance_shared": shared,
            "alliance_share_credits_percentage": percent, "extensions": list(extensions)}


class ShareTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "builds.json"
        self.manager = mock.Mock(dry_run=False)
        self.manager._act.return_value = True
        self.manager.api.request.return_value = {"status": 302}
        self.page = OPEN

    def share(self, *buildings):
        self.manager.api.get_html.side_effect = lambda path: self.page.format(path.split("/")[2])
        building_share.share(StationBuilder(self.manager, {}, path=self.path), list(buildings))

    def prices(self):
        return [c.args[2] for c in self.manager._act.call_args_list]

    def test_shares_for_20_percent_once(self):
        self.share(building(1))
        self.manager.api.request.assert_called_once_with("/buildings/1/alliance")
        self.assertEqual(self.prices(), ["/buildings/1/alliance_costs/2"])
        self.share(building(1))  # the player took it back
        self.assertEqual(len(self.prices()), 1)

    def test_never_toggles_a_shared_one_off(self):
        self.page = SHARED
        self.share(building(1), building(2, shared=True, percent=10), building(3, shared=True, percent=20))
        self.manager.api.request.assert_not_called()
        self.assertEqual(self.prices(), ["/buildings/1/alliance_costs/2", "/buildings/2/alliance_costs/2"])

    def test_only_hospitals_and_finished_cells(self):
        cell = {"caption": "Zelle", "available": True}
        self.share(building(1, 6), building(2, 6, extensions=[{**cell, "available": False}]), building(3, 6, extensions=[cell]))
        self.assertEqual(self.prices(), ["/buildings/3/alliance_costs/2"])

    def test_nothing_without_an_alliance_and_no_request_in_a_trial_run(self):
        self.page = "<p>{0}</p>"
        self.share(building(1))
        self.manager._act.assert_not_called()
        self.page, self.manager.dry_run = OPEN, True
        self.share(building(1))
        self.manager.api.request.assert_not_called()


if __name__ == "__main__":
    unittest.main()
