"""
Translates the vehicle names of the game's texts into vehicle type ids (master data: vehicle_data.py).

The texts use singular, plural, short forms and alternatives ('A oder B'), hence the name tables below.
"""
import re

from . import vehicle_data


# Vehicles the game accepts in place of another one (own type first, substitutes after).
SUBSTITUTES = {
    "NEF": [29, 74, 31, 157, 149],  # NEF, NAW, RTH, RTH Winde, GW-Bergrettung (NEF)
    "RTW": [28, 74],                # RTW, NAW
    "RTH": [31, 157],               # RTH, RTH Winde (patients asking for "RTH")
    "Polizeihubschrauber": [61, 156],  # without and with a winch
}


class VehicleManager:
    """Name lookup; names without a match are counted in missingVehicles."""
    def __init__(self):
        self.missingVehicles = {}
        self.reload()

    def reload(self):
        """Reads the vehicle types again, after new ones were fetched."""
        self.dataSortByID = vehicle_data.load()
        self.dataSortByName = self.sortToName()

    def sortToName(self):
        """{caption: vehicle data + 'ids' of all types with this caption}."""
        dataID = self.dataSortByID
        dataSortByName = {}

        for i, values in dataID.items():
            name = values['caption']
            entry = dataSortByName.setdefault(name, {'id': i, 'ids': []} | values)
            entry['ids'].append(int(i))  # same caption can exist for several types (e.g. NEA50)

        return dataSortByName

    def getKey(self, data, searchvalue, category=None):
        """First key whose value (or whose field `category`) equals searchvalue, None without a match."""
        if category is not None:
            for key, value in data.items():
                categoryValue = value[category]
                if categoryValue == searchvalue:
                    return key
        else:
            for key, value in data.items():
                for i in value.items():
                    if i[1] == searchvalue:
                        return key
        return None

    def getID(self, vehiclename):
        """
        Type ids that fulfil the need, preferred type first; None if the name is unknown.
        Order: allowed substitutes, exact caption, short name in brackets, special names, name table.
        """
        # mission texts mix normal and non-breaking spaces ("Radlader\xa0(BRmG\xa0R)")
        vehiclename = " ".join(vehiclename.split())
        if vehiclename.isdigit():
            return None  # parsing artefact from the mission help page, not a vehicle
        if vehiclename.strip() in SUBSTITUTES:
            return list(SUBSTITUTES[vehiclename.strip()])
        id = self.trydataName(vehiclename)
        if id is None:  # "Gerätekraftwagen (GKW)", "THW-Einsatzleitung (MTW-TZ)": the short name is in brackets
            bracket = re.search(r"\(([^()]+)\)\s*$", vehiclename)
            if bracket:
                id = self.trydataName(bracket.group(1).strip())
        if id is None and vehiclename.startswith("Seenotrettungs"):
            # "Seenotrettungsboote oder Seenotrettungskreuzer": the boat first, the cruiser needs a trained crew
            id = [i for i, name in ((160, "boot"), (159, "kreuzer")) if f"Seenotrettungs{name}" in vehiclename] or None
        if id is None:
            id = {"Lüfter": [114, 115, 116],             # GW-Lüfter, Anh Lüfter, AB-Lüfter
                  "Schmutzwasserpumpe": [101],            # Anh SwPu
                  "Schmutzwasserpumpen": [101],
                  "Polizeipferd": [134, 135],             # Pferdetransporter klein / groß
                  "Polizeipferde": [134, 135],
                  "SEK-Fahrzeug": [79, 80],               # SEK - ZF, SEK - MTF
                  "SEK-Fahrzeuge": [79, 80],
                  "Boot": [70, 66, 71],                   # MZB, Anh MzB, AB-MZB (the game adds the towing vehicle)
                  "Boote": [70, 66, 71],
                  "Bahnrettungsfahrzeug": [162, 163, 164],    # RW-Schiene, HLF Schiene, AB-Schiene
                  "Bahnrettungsfahrzeuge": [162, 163, 164],
                  "TLF-W": [187, 188],                    # TLF 3000 W, TLF 5000 W
                  "MTW FGr K": [148],                     # the type itself is called "MTW-FGr K"
                  "R": [43]}.get(vehiclename)             # rest of "Radlader (BRmG R)" from the help page
        if id is None:
            id = self.tryNameTable(vehiclename)
            if id is None:
                print(f"Vehicle {vehiclename} not found")
                self.missingVehicles = addToDic(self.missingVehicles, vehiclename)
        return id

    def trydataName(self, vehiclename):
        try:
            return list(self.dataSortByName[vehiclename]['ids'])
        except KeyError:
            return None
    def tryNameTable(self, vehiclename):
        """Looks for known words inside the name; the order matters (special before general)."""
        if vehiclename == "Gefangenentransport":
            return [52, 32]  # GefKw, FuStW
        # Rettungsdienst
        elif vehiclename.find("RTW oder KTW") > -1:
            return [28, 38, 58]
        #Feuerwehr
        elif vehiclename.find("Löschfahrzeug") > -1 or vehiclename.find("Feuerlöschpumpe") > -1:
            return [0,1,6,7,8,9,30,37,88,89,90, 17,18,19,20,21,22,23,24,25,26,87,121]
        elif vehiclename.find("Drehleiter") > -1:
            return [2]
        elif vehiclename.find("Rüstwagen") +  vehiclename.find("HLF")> -2:
            return [30, 4]
        elif vehiclename.find("GW-Atemschutz") > -1:
            return [5]
        elif vehiclename.find("Schlauchwagen") > -1:
            return [14,13,11,15,16,143]
        elif vehiclename.find("Flugfeldlöschfahrzeug") > -1:
            return [75]
        elif vehiclename.find('Dienstgruppenleitung') > -1 or vehiclename.find('FuStW (DGL)') > -1:
            return [103]  # FuStW (DGL); a normal FuStW does not count
        elif vehiclename.find('Funkstreifenwagen') > -1:
            ids = [32]  # FuStW only: the few FuStW (DGL) stay free for DGL requirements
            if vehiclename.find('Polizeimotorr') > -1:
                ids.append(95)
            if vehiclename.find('Zivilstreifenwagen') > -1:
                ids.append(98)
            return ids
        elif vehiclename.find('ELW 2') > -1:
            return [34]
        elif vehiclename.find('GW-Mess') > -1:
            return [12]
        elif vehiclename.find('Radlader') > -1 or vehiclename.find('BRmG') > -1:
            return [43]
        elif vehiclename.find('Drucklufterzeugung') > -1:
            return [44]
        elif vehiclename.find('K 9') > -1:
            return [42]
        elif vehiclename.find('Rettungshund') > -1:
            return [91, 153]
        elif vehiclename.find('Betreuungs- und Verpflegungsausstattung') > -1:
            return [130, 131, 133]
        elif vehiclename.find('MEK') > -1:
            return [81, 82]
        elif vehiclename.find('Drohne') > -1:
            return [126, 127, 125, 128, 129]  # MTF Drohne, GW-UAS, MTW-Tr UL, ELW Drohne, ELW 2 Drohne
        elif vehiclename.find('Wasserwerfer') > -1:
            return [72]  # WaWe 10
        elif vehiclename.find('Rettungstreppe') > -1:
            return [76]
        # Bergrettung / Luftrettung
        elif vehiclename.find('Höhenrettung (Bergrettung)') > -1:
            return [158, 155]
        elif vehiclename.find('Bergrettungsfahrzeug') > -1:
            return [150, 149]
        elif vehiclename.find('Hubschrauber mit Winde') > -1:
            return [157, 156]
        elif vehiclename.find('FwK') > -1 or vehiclename.find('Feuerwehrkran') > -1 or vehiclename.find('Feuerwehrkräne') > -1:
            return [57]

    def tryName(self, vehiclename):
        """Exact names only (older table)."""
        #Feuerwehr
        if vehiclename == 'Löschfahrzeug':
            return [0,1,6,7,8,9,30,37,88,89,90, 17,18,19,20,21,22,23,24,25,26,87,121]
        elif vehiclename == 'Löschfahrzeuge':
            return [0,1,6,7,8,9,30,37,88,89,90, 17,18,19,20,21,22,23,24,25,26,87,121]
        elif vehiclename == 'Löschfahrzeug (LF)':
            return [0,1,6,7,8,9,30,37,88,89,90, 17,18,19,20,21,22,23,24,25,26,87,121]
        elif vehiclename == 'Löschfahrzeuge (LF)':
            return [0,1,6,7,8,9,30,37,88,89,90, 17,18,19,20,21,22,23,24,25,26,87,121]
        elif vehiclename == 'Drehleiter (DLK 23)':
            return [2]
        elif vehiclename == 'Drehleitern (DLK 23)':
            return [2]
        elif vehiclename == 'Rüstwagen':
            return [30, 4]
        elif vehiclename == 'Rüstwagen oder HLF':
            return [30, 4]
        elif vehiclename == 'GW-Atemschutz':
            return [5]
        elif vehiclename == 'Schlauchwagen (GW-L2 Wasser oder SW)':
            return [14,13,11,15,16,143]
        elif vehiclename == "Flugfeldlöschfahrzeug":
            return [75]
        elif vehiclename == "Flugfeldlöschfahrzeuge":
            return [75]
        elif vehiclename == 'Feuerwehrkräne (FwK)':
            return [57]
        elif vehiclename == 'Feuerwehrkräne':
            return [57]
        elif vehiclename == 'Feuerwehrkran':
            return [57]
        elif vehiclename == 'FwK':
            return [57]
        elif vehiclename == 'ELW 2':
            return [34]

        # Polizei
        elif vehiclename == 'Funkstreifenwagen':
            return [32]
        elif vehiclename == 'Funkstreifenwagen oder Polizeimotorrad':
            return [32, 95, 103]
        elif vehiclename == 'Funkstreifenwagen oder Polizeimotorräder':
            return [32, 95, 103]
        elif vehiclename == 'Funkstreifenwagen oder Zivilstreifenwagen oder Polizeimotorrad':
            return [32, 95, 98, 103]

def addToDic(dic, key):
    dic[key] = dic.get(key, 0) + 1
    return dic


def main():
    vehicle = VehicleManager()
    print(vehicle.getID('GW-Höhenrettung'))
    print(vehicle.getID('Schlauchwagen (GW-L2 Wasser oder SW)'))
    print(vehicle.getID('Schlauchwagen'))
    #print(vehicle.getKey(vehicle.dataSortByID, 'LF 20'))

if __name__ == "__main__":
    main()
