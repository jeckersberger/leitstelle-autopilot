"""
Entry point: reads the configuration, starts the dashboard and keeps the bot's main loop running.

One cycle: read the mission list, share with the alliance, answer radio calls (Sprechwünsche), alarm
vehicles; every now and then collect rewards and run the training/expansion step.
"""
import os
import subprocess
import sys
import time
import configparser

from missionchief import account, accounts, activity, area_map, balance, browser as chrome, build_zone, control, dashboard, placement, problems, unknown, updater, vehicle_data
from missionchief.alliance_share import AllianceShare
from missionchief.game_api import GameApi
from missionchief.launcher import NO_BROWSER, is_running, start_bot
from missionchief.mission import vehicle_manager
from missionchief.mission_manager import MissionManager
from missionchief.paths import ACCOUNT, ROOT, SERVERS_FILE
from missionchief.rewards import INTERVAL_SECONDS as REWARDS_INTERVAL, Rewards
from missionchief.session import SessionLost, acquire_lock, check_browser, is_logged_in, login, player_id, supervise
from missionchief.sprechwunsch import Sprechwunsch
from missionchief.training_manager import TrainingManager, load_vehicle_types
from missionchief.workers import WorkerPool

# config
config = account.load_config()
SERVER = config['DEFAULT']['server']
MISSION_BATCH_NUM = int(config['DEFAULT']['mission_batch_amount'])  # Max Number of Missions
VERBAND_ALERT = config['DEFAULT'].getboolean('verband_alert', fallback=False)  # until the dashboard switch is used
UPGRADE_BOT = bool(int(config['DEFAULT']['upgrade_bot']))
# Probelauf: plans are only logged, nothing is bought or started
DRY_RUN = config['DEFAULT'].getboolean('dry_run', fallback=True)
# until it is set in the dashboard
CREDIT_RESERVE = config['DEFAULT'].getint('credit_reserve', fallback=1_000_000)
UPGRADE_INTERVAL = config['DEFAULT'].getint('upgrade_interval_minutes', fallback=30) * 60

servers = configparser.ConfigParser()
servers.read(SERVERS_FILE, encoding='utf-8')
BASE_URL = servers[SERVER]['url'].rstrip('/')

HEADLESS = config['DEFAULT'].getboolean('headless_mode', fallback=False)
# Optional: stop cleanly after N seconds (useful for test runs), 0 = run forever
MAX_RUNTIME = int(os.environ.get('MAX_RUNTIME_SECONDS', '0'))

DASHBOARD = config['DEFAULT'].getboolean('dashboard', fallback=True)
# How much is done at the same time, see workers.py (the name is from the time when each needed a browser)
PARALLEL = max(1, config['DEFAULT'].getint('parallel_browsers', fallback=3))
STARTED = 0.0  # set by run()
MAX_ERRORS_IN_A_ROW = 5  # then a new session is started
TYPES_INTERVAL = 24 * 3600  # how often it is checked whether the vehicle list is due

# Seconds from one look at the mission list to the next, with and without something to do: loading it costs the most
CYCLE_BUSY, CYCLE_IDLE = 5, 10

chrome_options = chrome.options_for(HEADLESS, BASE_URL)


def new_browser():
    return chrome.start(chrome_options)


def run_session(email, password):
    """
    One login with its browser; returns after MAX_RUNTIME or when another account was entered, raises
    when the session cannot go on.
    """
    browser, pool = new_browser(), None
    try:
        activity.set_state(chrome=browser.capabilities.get("browserVersion"))
        login(browser, BASE_URL, email, password)
        account.accepted((email, password), player_id(browser))
        print("Logged in")
        game_api = GameApi(browser)
        mission_manager = MissionManager(browser, game_api)
        pool = mission_manager.pool = WorkerPool(browser, PARALLEL)
        main_loop(browser, game_api, mission_manager)
    finally:
        if pool:
            pool.close()
        try:
            browser.quit()
        except Exception:
            pass


def should_exit():
    """True when this process is to end: for a new version or because the player stopped the bot."""
    return updater.restart_requested.is_set() or control.stop_requested.is_set()


def should_end():
    """True when the running session is to end."""
    return should_exit() or account.changed.is_set()


def main_loop(browser, game_api, mission_manager):
    """
    Repeats the cycle until MAX_RUNTIME is over, an update was installed or the account changed; raises SessionLost when a
    fresh login is needed.
    """
    radio = Sprechwunsch(browser, game_api)
    alliance = AllianceShare(browser)
    dry_run = control.read().get("dry_run", DRY_RUN)  # the dashboard switch beats the config
    reserve = control.read().get("credit_reserve", CREDIT_RESERVE)
    activity.set_state(status="running", dry_run=dry_run, upgrade_bot=UPGRADE_BOT,
                       credit_reserve=reserve if UPGRADE_BOT else None)
    activity.log("info", "Bot gestartet" + (" (Ausbau im Probelauf)" if UPGRADE_BOT and dry_run else ""))
    training = TrainingManager(game_api, mission_manager.shortages, alliance_needs=mission_manager.alliance_needs,
                               reserve=reserve, dry_run=dry_run) if UPGRADE_BOT else None
    # give the shortage tracker a few cycles first; a restart does not trigger an extra run
    next_upgrade = max(time.time() + 120, TrainingManager.last_run() + UPGRADE_INTERVAL)
    next_credits = 0
    next_rewards = 0  # right after start
    next_types = 0
    rewards = Rewards(game_api)
    credits_start = None
    errors = 0
    try:
        buildings = game_api.buildings()
        build_zone.apply(control.read().get("belt_km", placement.EXPAND_KM))
        build_zone.fix_core(buildings)
        area_map.save(buildings)
    except Exception as e:
        problems.caught("Karte des Hauptgebiets", e, step=False)
    while not should_end() and (not MAX_RUNTIME or time.time() - STARTED < MAX_RUNTIME):
        cycle_started = time.time()
        try:
            switches = control.read()
            if training and "dry_run" in switches and training.dry_run != switches["dry_run"]:
                training.dry_run = switches["dry_run"]
                activity.set_state(dry_run=training.dry_run)
            if training and training.reserve != switches.get("credit_reserve", CREDIT_RESERVE):
                training.reserve = switches.get("credit_reserve", CREDIT_RESERVE)
                activity.set_state(credit_reserve=training.reserve)
            if training:
                training.keep_profit = switches.get("keep_profit", balance.KEEP_PROFIT)
            if switches.get("paused"):
                activity.set_state(status="paused")
                time.sleep(3)
                continue
            activity.set_state(status="running")

            # Sprechwünsche first: every transport frees a vehicle and lets a mission finish
            build_zone.apply(switches.get("belt_km", placement.EXPAND_KM))
            check_browser(browser)
            mission_manager.help_alliance = switches.get("alliance_missions", True)
            mission_manager.build_missions()
            if not mission_manager.missions and not is_logged_in(browser):
                raise SessionLost("vom Spiel abgemeldet")
            share = switches.get("share_alliance", VERBAND_ALERT)
            activity.set_state(share_alliance=share)
            if share:
                try:
                    alliance.run([m.id for m in mission_manager.own_missions()])
                    problems.worked("Im Verband teilen")
                except Exception as e:
                    problems.caught("Im Verband teilen", e)
            vehicles = game_api.vehicles()  # once per cycle: it is a long list
            try:
                radio.sprechwunsch(vehicles)
                problems.worked("Sprechwünsche")
            except Exception as e:
                problems.caught("Sprechwünsche", e)

            results = mission_manager.process_missions(MISSION_BATCH_NUM, vehicles)

            if time.time() >= next_credits:  # keeps credits and today's profit on the dashboard current
                next_credits = time.time() + 60
                try:
                    credits_now = game_api.credits()
                    credits_start = credits_start if credits_start is not None else credits_now
                    activity.set_state(credits=credits_now, credits_start=credits_start)
                    activity.set_state(today=balance.today(game_api.get_html(balance.DAY_PAGE)))
                    problems.worked("Credits und Gewinn lesen")
                except Exception as e:
                    problems.caught("Credits und Gewinn lesen", e)

            if time.time() >= next_types:  # new vehicles of the game
                next_types = time.time() + TYPES_INTERVAL
                new_types = vehicle_data.refresh()
                unknown.check_buildings()
                vehicle_manager.reload()
                if training:
                    training.vehicle_types = load_vehicle_types()
                if new_types:
                    activity.log("info", "Neue Fahrzeuge im Spiel erkannt: " + ", ".join(new_types))

            if time.time() >= next_rewards:  # login bonus, advent calendar, tasks and events
                next_rewards = time.time() + REWARDS_INTERVAL
                for text in rewards.collect():
                    print(f"Reward: {text}")

            if training and time.time() >= next_upgrade:
                next_upgrade = time.time() + UPGRADE_INTERVAL
                try:
                    training.run()
                    problems.worked("Ausbildung und Ausbau")
                except Exception as e:
                    problems.caught("Ausbildung und Ausbau", e)

            cycle = CYCLE_BUSY if results else CYCLE_IDLE
            problems.worked("Durchlauf")
            control.stop_requested.wait(max(0, cycle_started + cycle - time.time()))
            errors = 0

        except SessionLost:
            raise
        except Exception as e:
            errors += 1
            problems.caught("Durchlauf", e)
            if errors >= MAX_ERRORS_IN_A_ROW:
                raise SessionLost(f"{errors} Fehler hintereinander")
            time.sleep(10)  # Wait before retrying


def run():
    """The whole life of the bot process: one bot at a time, dashboard, sessions, restart after an update."""
    global STARTED
    STARTED = time.time()
    problems.install()
    lock = acquire_lock()  # two bots would alarm everything twice
    if not lock:
        raise SystemExit("Der Bot läuft schon.")
    accounts.started(ACCOUNT)
    server = None
    if not DASHBOARD and not account.stored():
        raise SystemExit("Keine Zugangsdaten: in config/config.ini eintragen oder das Dashboard einschalten.")
    if DASHBOARD:
        activity.set_state(status="starting")
        open_page = config['DEFAULT'].getboolean('dashboard_open', fallback=True) and not os.environ.get(NO_BROWSER)
        port = accounts.port(ACCOUNT)
        server = dashboard.start(port, open_browser=open_page)
        if not server and is_running(f"http://127.0.0.1:{port}/"):
            raise SystemExit("Der Bot läuft schon.")
        updater.start(f"http://127.0.0.1:{port}/")
    try:
        while not supervise(lambda: account.run(run_session, should_exit), sleep=control.stop_requested.wait) and server:
            account.refuse_stored("Das Spiel nimmt die gespeicherten Zugangsdaten nicht mehr an.")
    finally:
        activity.set_state(status="stopped")
    if updater.restart_requested.is_set() and not control.stop_requested.is_set():
        # new version: free lock and port, then hand over to a fresh process
        lock.close()
        if server:
            server.shutdown()
            server.server_close()
        others = accounts.stop_others(ACCOUNT, "update")  # they run from the same files
        if updater.finish():
            return
        for n in others:
            start_bot(n)
        raise SystemExit(subprocess.call([sys.executable, str(ROOT / "main.py")],
                                         env={**os.environ, NO_BROWSER: "1"}, stdout=sys.stdout, stderr=sys.stderr))


if __name__ == "__main__":
    run()
