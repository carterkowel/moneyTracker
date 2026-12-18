"""Sending the eating-out score to an MQTT broker, for a gadget. A fake client stands in for the broker."""
import datetime as dt
import json

import pytest

from core import repo, score, score_mqtt
from test_score import _Today, half_year

import publish_score

BROKER = score_mqtt.Broker(host="example.emqxsl.com", port=8883, user="laptop", password="secret",
                           topic="moneytracker/score")


class _Reason:
    def __init__(self, failure, text="Success"):
        self.is_failure, self.text = failure, text

    def __str__(self):
        return self.text


class FakeClient:
    """Records what moneyTracker asks of paho's client, and plays the broker's part."""
    sent = []

    def __init__(self, refuse=False, unreachable=False, never_confirms=False):
        self.refuse, self.unreachable, self.never_confirms = refuse, unreachable, never_confirms
        self.tls = self.login = None
        self.on_connect = None
        self.disconnected = False

    def tls_set(self):
        self.tls = True

    def username_pw_set(self, user, password):
        self.login = (user, password)

    def connect(self, host, port, keepalive):
        if self.unreachable:
            raise OSError("getaddrinfo failed")
        self.on_connect(self, None, {}, _Reason(self.refuse, "Not authorized" if self.refuse else "Success"), None)

    def loop_start(self):
        pass

    def loop_stop(self):
        pass

    def disconnect(self):
        self.disconnected = True

    def publish(self, topic, payload, qos, retain):
        delivered = not (self.refuse or self.never_confirms)
        if delivered:
            FakeClient.sent.append({"topic": topic, "payload": payload, "qos": qos, "retain": retain})

        class Info:
            def wait_for_publish(self, timeout):
                pass

            def is_published(self):
                return delivered
        return Info()


@pytest.fixture
def sent(monkeypatch):
    FakeClient.sent = []
    monkeypatch.setattr(score.dt, "date", _Today)  # December 13th, 2026
    return FakeClient.sent


def test_broker_from_env():
    assert score_mqtt.broker_from_env({}) is None
    assert score_mqtt.broker_from_env({"MONEYTRACKER_MQTT_HOST": "  "}) is None
    assert score_mqtt.broker_from_env({"MONEYTRACKER_MQTT_HOST": "h.emqxsl.com", "MONEYTRACKER_MQTT_USER": "u",
                                       "MONEYTRACKER_MQTT_PASSWORD": "p"}) == score_mqtt.Broker(
        "h.emqxsl.com", 8883, "u", "p", "moneytracker/score")
    assert score_mqtt.broker_from_env({"MONEYTRACKER_MQTT_HOST": "h", "MONEYTRACKER_MQTT_PORT": "1883",
                                       "MONEYTRACKER_MQTT_TOPIC": "me/score"}).port == 1883


def test_sends_the_api_fields_retained(data_dir, sent):
    half_year()
    repo.set_setting(score.TARGET_SETTING, 400.0)
    client = FakeClient()
    assert score_mqtt.send(broker=BROKER, client_factory=lambda: client) == "sent"

    assert len(sent) == 1 and sent[0]["topic"] == "moneytracker/score"
    assert sent[0]["retain"] is True and sent[0]["qos"] == 1  # kept for a gadget that's off right now
    assert client.tls and client.login == ("laptop", "secret") and client.disconnected
    message = json.loads(sent[0]["payload"])
    assert list(message) == [*score.API_FIELDS, "sent_at"]
    assert (message["score"], message["label"], message["period"], message["spent"]) == (5, "A bit over", "2026-11",
                                                                                         480.0)
    assert message["sent_at"].endswith("Z") and len(sent[0]["payload"]) < 300  # fits a small client's buffer

    status = score_mqtt.status()
    assert status["ok"] and status["fields"]["score"] == 5 and status["topic"] == "moneytracker/score"


def test_sends_again_only_when_it_changes(data_dir, sent, monkeypatch):
    half_year()
    repo.set_setting(score.TARGET_SETTING, 400.0)
    send = lambda **kw: score_mqtt.send(broker=BROKER, client_factory=FakeClient, **kw)  # noqa: E731
    assert send() == "sent"
    assert send() == "unchanged" and len(sent) == 1

    repo.set_setting(score.TARGET_SETTING, 500.0)  # a new target: a new score
    assert send() == "sent" and json.loads(sent[-1]["payload"])["score"] == 7  # $480 against $500
    assert send(force=True) == "sent" and len(sent) == 3  # the Send now button

    # A day later, sent again anyway, in case the broker lost it
    later = score_mqtt._now() + score_mqtt.RESEND_AFTER
    monkeypatch.setattr(score_mqtt, "_now", lambda: later)
    assert send() == "sent" and len(sent) == 4


@pytest.mark.parametrize("client, error", [
    (dict(refuse=True), "refused the login: Not authorized"),
    (dict(unreachable=True), "Couldn't reach example.emqxsl.com:8883"),
    (dict(never_confirms=True), "didn't confirm"),
])
def test_failures_are_explained_and_tried_again(data_dir, sent, client, error):
    half_year()
    with pytest.raises(score_mqtt.SendError, match=error):
        score_mqtt.send(broker=BROKER, client_factory=lambda: FakeClient(**client))
    status = score_mqtt.status()
    assert not status["ok"] and error in status["error"]
    # Unchanged, but the last try failed: it tries again
    assert score_mqtt.send(broker=BROKER, client_factory=FakeClient) == "sent"
    assert score_mqtt.status()["ok"] and score_mqtt.status()["error"] is None


def test_not_set_up_or_demo(data_dir, sent, monkeypatch):
    monkeypatch.delenv("MONEYTRACKER_MQTT_HOST", raising=False)
    assert score_mqtt.send(client_factory=FakeClient) == "not set up"
    monkeypatch.setattr(score_mqtt.settings, "DEMO_MODE", True)
    assert score_mqtt.send(broker=BROKER, client_factory=FakeClient) == "not set up"
    assert sent == []


def test_without_data_it_says_so(data_dir, sent):
    score_mqtt.send(broker=BROKER, client_factory=FakeClient)
    message = json.loads(sent[0]["payload"])
    assert message["score"] is None and message["label"] == "No data"


def test_the_watcher_keeps_going(monkeypatch, capsys):
    calls = []

    def fake_send(force):
        calls.append(force)
        raise score_mqtt.SendError("offline")
    monkeypatch.setattr(publish_score, "load_dotenv", lambda override: None)
    monkeypatch.setattr(score_mqtt, "send", fake_send)
    assert publish_score.once(force=False) is False and calls == [False]
    assert "Not sent: offline" in capsys.readouterr().out
    with pytest.raises(SystemExit) as stop:
        publish_score.main([])  # once, forced
    assert stop.value.code == 1 and calls == [False, True]


def test_settings_page_shows_where_it_goes(client, monkeypatch):
    from pages.settings.components import gadget_status
    text = lambda c: " ".join(str(x) for x in _strings(c))  # noqa: E731
    assert "MQTT broker" in text(gadget_status(None, None))
    assert "Not sent yet" in text(gadget_status(BROKER, None))
    sent_at = dt.datetime(2026, 12, 13, 20, 5, tzinfo=dt.timezone.utc).isoformat()
    shown = text(gadget_status(BROKER, {"ok": False, "sent_at": sent_at, "tried_at": sent_at,
                                        "error": "The broker refused the login."}))
    assert "Last sent Dec 13" in shown and "failed: The broker refused the login." in shown


def _strings(component):
    if isinstance(component, (str, int, float)):
        yield component
        return
    children = getattr(component, "children", None)
    for child in children if isinstance(children, (list, tuple)) else [children] if children is not None else []:
        yield from _strings(child)
