"""
Shares the player's hospitals and cells with the alliance for 20 % of what a transport earns: others pay for a place
that would be empty otherwise. Done once per building, so what the player changes afterwards stays.
"""
import re

from .station_upgrades import _extensions

HOSPITAL = 4
CELLS = {"Zelle", "Großgewahrsam"}
PERCENT = 20
PRICE_STEP = PERCENT // 10  # the game's buttons: 0 = free, 1 = 10 % ... 5 = 50 %
MAX_PER_RUN = 5


def can_share(building):
    return building["building_type"] == HOSPITAL or any(
        e.get("caption") in CELLS and e.get("available", True) for e in _extensions(building))


def _is_shared(page, building_id):
    """True or False, None if the page has no such button (e.g. no alliance). The link itself only toggles."""
    button = re.search(rf'<a class="([^"]*)"[^>]*href="/buildings/{building_id}/alliance"', page or "")
    if not button:
        return None
    return "btn-danger" in button.group(1)


def share(builder, buildings):
    """A few buildings per run. builder: StationBuilder (its memory file and the manager that acts)."""
    manager = builder.manager
    done = {e["shared_id"] for e in builder.builds if "shared_id" in e}
    left = [b for b in buildings if can_share(b) and b["id"] not in done]
    for b in [b for b in left if not (b.get("is_alliance_shared") and b.get("alliance_share_credits_percentage") == PERCENT)][:MAX_PER_RUN]:
        shared = _is_shared(manager.api.get_html(f"/buildings/{b['id']}"), b["id"])
        if shared is None:
            continue
        if not shared and not manager.dry_run:
            if not 200 <= manager.api.request(f"/buildings/{b['id']}/alliance")["status"] < 400:
                continue
        if manager._act("info", f"{b['caption']}: im Verband für {PERCENT} % freigegeben",
                        f"/buildings/{b['id']}/alliance_costs/{PRICE_STEP}", method="GET", building=b["id"]):
            builder._remember(shared_id=b["id"])
