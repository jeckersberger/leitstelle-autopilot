"""Turns the needs a mission shows (vehicle names, fire fighters, litres) into vehicle types."""
from .vehicle_manager import VehicleManager

vehicle_manager = VehicleManager()

# Non-vehicle requirements from 'Fehlende ...' texts, converted to Löschfahrzeuge
LF_LABEL = "Löschfahrzeug (LF)"
PERSONNEL_PER_LF = 9
WATER_PER_LF = 2000  # litres


def translate_special(needs):
    """Turns personnel ('Feuerwehrleute') and water ('l. Wasser') needs into Löschfahrzeuge."""
    result = {}
    for name, amount in needs.items():
        if "Feuerwehrleute" in name:
            name, amount = LF_LABEL, -(-amount // PERSONNEL_PER_LF)
        elif "Wasser" in name and name.strip().startswith("l"):
            name, amount = LF_LABEL, -(-amount // WATER_PER_LF)
        result[name] = max(result.get(name, 0), amount)
    return result


def merge_by_type(needs):
    """
    Maps vehicle names to type ids. Different spellings of the same vehicle
    ('Löschfahrzeug (LF)', 'Löschfahrzeuge') resolve to the same ids and are
    merged with the maximum amount instead of being added up.
    """
    wanted = {}
    label_for = {}
    for vehicle, amount in needs.items():
        ids = vehicle_manager.getID(vehicle)
        if not ids:
            continue
        key = tuple(sorted(ids))
        if key in label_for:
            label = label_for[key]
            wanted[label] = (ids, max(wanted[label][1], amount))
        else:
            label_for[key] = vehicle
            wanted[vehicle] = (ids, amount)
    return wanted
