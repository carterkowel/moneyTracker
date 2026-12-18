"""
Sends the eating-out score to your MQTT broker (core/score_mqtt.py), so a desk
gadget can read it even when this computer is off.

    python src/publish_score.py           send it now, changed or not
    python src/publish_score.py --watch   keep running: every 2 minutes, send it
                                          if it changed (or a day has passed)

--watch is what Task Scheduler runs at logon. It reads .env again each time,
so a broker added to .env later is picked up without a restart, and it keeps
going through network outages: it tries again next time.
"""
import argparse
import datetime as dt
import sys
import time

from dotenv import load_dotenv

from config import settings
from core import score_mqtt


def _log(text):
    print(f"[{dt.datetime.now():%Y-%m-%d %H:%M:%S}] {text}", flush=True)


def once(force):
    load_dotenv(override=True)
    try:
        outcome = score_mqtt.send(force=force)
    except score_mqtt.SendError as e:
        _log(f"Not sent: {e}")
        return False
    if outcome == "not set up":
        _log("No broker set up: add MONEYTRACKER_MQTT_HOST and the rest to .env (see .env.example).")
    elif outcome == "sent":
        _log(f"Sent to {score_mqtt.broker_from_env().topic}.")
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    parser.add_argument("--watch", action="store_true", help="keep running, sending the score when it changes")
    parser.add_argument("--every", type=int, default=120, help="seconds between checks with --watch (default 120)")
    args = parser.parse_args(argv)
    if settings.DEMO_MODE:
        sys.exit("The score is your own data, so it isn't sent in demo mode.")
    if not args.watch:
        sys.exit(0 if once(force=True) else 1)
    _log(f"Watching the score, every {args.every} seconds.")
    while True:
        try:
            once(force=False)
        except Exception as e:  # e.g. the database busy mid-import: try again next round
            _log(f"Skipped this round: {e!r}")
        time.sleep(max(30, args.every))


if __name__ == "__main__":
    main()
