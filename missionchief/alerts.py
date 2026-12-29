"""Reads what the patients of the open mission page ask for ('Wir benötigen: RTW, NEF')."""
from selenium.common.exceptions import NoSuchElementException, ElementClickInterceptedException, \
    ElementNotInteractableException, NoSuchElementException, TimeoutException, StaleElementReferenceException
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
import time

from . import unknown

BASE_URL = "https://www.leitstellenspiel.de/"

def addToDic(dic, key, stack=True):
    """Counts one more `key`; with stack=False the amount stays at 1 (e.g. one LNA per mission)."""
    if stack and key in dic:
        dic[key] += 1
    else:
        dic[key] = 1
    return dic

PATIENT_ALERT_XPATH = "//div[contains(@class,'mission_patient')]//div[contains(@class,'alert-danger')]"
STACKING = {"RTW": True, "NEF": True, "RTH": True, "KdoW-OrgL": False, "KdoW-LNA": False,
            "Löschfahrzeug (LF)": False, "Bergrettungsfahrzeug": False}
# The game writes the short form in patient alerts
ALIASES = {"LNA": "KdoW-LNA", "OrgL": "KdoW-OrgL", "Bergrettung": "Bergrettungsfahrzeug",
           "Tragehilfe (z.B. durch ein LF)": "Löschfahrzeug (LF)"}


def parse_patient_alert(text, counts):
    """'Wir benötigen: RTW, NEF' -> adds one RTW and one NEF to counts."""
    first_line = text.split("\n")[0]
    for item in first_line.split(":")[-1].split(","):
        vehicle = ALIASES.get(item.strip(), item.strip())
        if vehicle in STACKING:
            addToDic(counts, vehicle, stack=STACKING[vehicle])
        elif ":" in first_line and vehicle:
            unknown.report([vehicle], "Patient")
    return counts


def alerts(browser):
    """
    Counts vehicles requested by patients. Only patients that show a red
    'Wir benötigen: ...' alert need something; patients without alert are cared for.
    """
    counts = {}
    for alert in browser.find_elements('xpath', PATIENT_ALERT_XPATH):
        try:
            parse_patient_alert(alert.text, counts)
        except StaleElementReferenceException:
            continue
    return counts
