"""Reads the vehicle requirements from the mission's help page."""
from selenium.webdriver.common.by import By

HELP_TABLES = "//div[@class='col-md-4']"


def findInfo(browser, href):
    """
    {vehicle name: amount} for the mission at `href`. A vehicle with a requirement probability of 50 % or
    less is left out: it is only sent when the game really asks for it.
    """
    browser.get(href)
    hrefhelp = browser.find_element(By.ID, 'mission_help')
    browser.execute_script("arguments[0].click();", hrefhelp)
    tables = browser.find_elements('xpath', HELP_TABLES)
    vehicleList = tables[1].text
    vehicleList = vehicleList.split("\n")[1:]
    neededVehicles = []
    for i in vehicleList:
        listVehicletoAmount = i.split(' ')[1:]
        if len(listVehicletoAmount) > 2:
            newele = [" ".join(listVehicletoAmount[:-1]), listVehicletoAmount[-1]]
            listVehicletoAmount = newele
        if listVehicletoAmount[0].find("Anforderungswahrscheinlichkeit") > -1:
            if int(listVehicletoAmount[-1]) > 50:
                continue
            else:
                neededVehicles = neededVehicles[:-1]
                continue
        neededVehicles.append(listVehicletoAmount)
    requirements = {}
    for i in neededVehicles:
        try:
            requirements.update({i[0]: int(i[-1])})
        except ValueError:
            print(f"FindEinsatz.py {i[0]} is not a number")
            continue
    return requirements