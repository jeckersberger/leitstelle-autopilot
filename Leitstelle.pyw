"""Double-click to start the bot with its own window. `python Leitstelle.pyw --verknuepfung` adds a desktop icon."""
import sys

from missionchief.launcher import main

main(sys.argv[1:])
