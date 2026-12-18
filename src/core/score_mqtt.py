"""
Sending the eating-out score (core/score.py) to an MQTT broker, such as a free
EMQX Serverless deployment, so a desk gadget or a phone can read it without this
computer being on.

The score only changes when you import statements, edit transactions or
change the target, so it's sent as a *retained* message: the broker keeps
the latest one and hands it to the gadget whenever it connects, even if it
was off when the score was sent.

    send()       send the score if it changed since the last time it was sent
                 (or if a day has passed, or with force=True)
    status()     what was last sent, when, and whether it worked

What's sent is the API's fields (score.API_FIELDS) plus sent_at, the time it
was sent (UTC, ISO 8601). Nothing else leaves this computer: no
transactions, merchants or statements.

Settings, in .env (see .env.example):
    MONEYTRACKER_MQTT_HOST      the broker's address, e.g. abc123.ala.us-east-1.emqxsl.com
    MONEYTRACKER_MQTT_PORT      default 8883 (MQTT over TLS)
    MONEYTRACKER_MQTT_USER      a credential allowed to publish
    MONEYTRACKER_MQTT_PASSWORD
    MONEYTRACKER_MQTT_TOPIC     default moneytracker/score
"""
import datetime as dt
import json
import os
import secrets
import sqlite3
from dataclasses import dataclass

from config import settings
from core import db, score

STATUS_KEY = "score_mqtt_status"  # in the meta table: what was last sent, and how it went
RESEND_AFTER = dt.timedelta(days=1)  # send again even without a change, in case the broker lost it
TIMEOUT_SECONDS = 15
DEFAULT_TOPIC = "moneytracker/score"


class SendError(Exception):
    """The score couldn't be sent; the message says why, for people."""


@dataclass(frozen=True)
class Broker:
    host: str
    port: int
    user: str
    password: str
    topic: str


def broker_from_env(env=None):
    """The broker set in .env, or None if it isn't set up."""
    env = os.environ if env is None else env
    host = env.get("MONEYTRACKER_MQTT_HOST", "").strip()
    if not host:
        return None
    return Broker(host=host, port=int(env.get("MONEYTRACKER_MQTT_PORT") or 8883),
                  user=env.get("MONEYTRACKER_MQTT_USER", ""), password=env.get("MONEYTRACKER_MQTT_PASSWORD", ""),
                  topic=env.get("MONEYTRACKER_MQTT_TOPIC", "").strip() or DEFAULT_TOPIC)


def _now():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0)


def body(fields, sent_at):
    """The message: the score's fields and when it was sent, as compact JSON."""
    return json.dumps({**fields, "sent_at": sent_at.isoformat().replace("+00:00", "Z")}, separators=(",", ":"))


def publish(broker, payload, client_factory=None):
    """
    Send `payload` to the broker as a retained message, over TLS, and wait
    until the broker has it.

    Raises:
        SendError: If it can't connect, log in or deliver in time.
    """
    try:
        from paho.mqtt import client as mqtt
    except ImportError:
        raise SendError("paho-mqtt isn't installed. Run: pip install paho-mqtt") from None

    factory = client_factory or (lambda: mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                                                     client_id=f"moneytracker-{secrets.token_hex(4)}"))
    client = factory()
    if broker.port != 1883:
        client.tls_set()  # the system's certificate authorities
    if broker.user:
        client.username_pw_set(broker.user, broker.password)

    refused = []
    client.on_connect = lambda c, userdata, flags, reason, props: reason.is_failure and refused.append(str(reason))
    try:
        client.connect(broker.host, broker.port, keepalive=30)
    except Exception as e:  # DNS, TLS, network: the wording varies by system
        raise SendError(f"Couldn't reach {broker.host}:{broker.port} ({e}).") from None
    client.loop_start()
    try:
        info = client.publish(broker.topic, payload, qos=1, retain=True)
        info.wait_for_publish(timeout=TIMEOUT_SECONDS)
        if refused:
            raise SendError(f"The broker refused the login: {refused[0]}. Check the user name and password.")
        if not info.is_published():
            raise SendError(f"The broker didn't confirm the message within {TIMEOUT_SECONDS} seconds.")
    except (ValueError, RuntimeError) as e:  # paho raises these when the connection drops while waiting
        raise SendError(refused and f"The broker refused the login: {refused[0]}. Check the user name "
                        f"and password." or f"The connection closed before the message was sent ({e}).") from None
    finally:
        client.disconnect()
        client.loop_stop()


def status(conn=None):
    """What was last sent: {'at', 'ok', 'error', 'fields', 'topic'}, or None if nothing was tried yet."""
    if conn is not None:
        return db.get_meta(conn, STATUS_KEY)
    with db.connect() as conn:
        return db.get_meta(conn, STATUS_KEY)


def _due(fields, last, now):
    """Whether these fields need sending, given the last status."""
    if not last or not last.get("ok") or last.get("fields") != fields:
        return True
    return now - dt.datetime.fromisoformat(last["sent_at"]) >= RESEND_AFTER


def send(force=False, broker=None, today=None, client_factory=None):
    """
    Send the score if it changed since it was last sent, if a day has passed,
    or if `force`. Records how it went (status()).

    Returns:
        str: What happened, for people: 'sent', 'unchanged' or 'not set up'.

    Raises:
        SendError: If it couldn't be sent (also recorded in status()).
    """
    if settings.DEMO_MODE:
        return "not set up"
    broker = broker or broker_from_env()
    if broker is None:
        return "not set up"
    try:
        fields = score.for_api(settings.DB_PATH, today)
    except sqlite3.Error:
        fields = {k: None for k in score.API_FIELDS} | {"label": score.load_config()["no_data_label"]}

    now = _now()
    with db.connect() as conn:
        last = db.get_meta(conn, STATUS_KEY)
    if not force and not _due(fields, last, now):
        return "unchanged"

    try:
        publish(broker, body(fields, now), client_factory)
    except SendError as e:
        _record({**(last or {}), "ok": False, "error": str(e), "tried_at": now.isoformat(), "topic": broker.topic})
        raise
    _record({"ok": True, "error": None, "fields": fields, "sent_at": now.isoformat(), "tried_at": now.isoformat(),
             "topic": broker.topic, "host": broker.host})
    return "sent"


def _record(value):
    with db.connect() as conn:
        db.set_meta(conn, STATUS_KEY, value)
