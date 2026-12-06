"""Climate alerts: check the ThingSpeak feed, push to ntfy only when something changes.

Env: TS_READ_KEY, NTFY_TOPIC. State (what was already reported) lives in state.json.
"""
import json, os, sys, time, urllib.request
from datetime import datetime

CHANNEL = 3610963
HOT, COLD, HUMID, DRY, BAT_LOW = 30, 15, 70, 25, 20
STATE = "state.json"


def num(v):
    return None if v in (None, "") else float(v)


def problems(feeds, now):
    if not feeds:
        return {"offline": "No readings at all"}
    times = [datetime.fromisoformat(f["created_at"].replace("Z", "+00:00")).timestamp() for f in feeds]
    age = now - times[-1]
    p = {}
    if age > 2.5 * (60 if feeds[-1].get("field7") == "1" or feeds[-1].get("field8") == "0" else 1800):  # charger or always awake: every min; deep sleep: every 30 min
        p["offline"] = "No reading for %d min, the box may be off or out of Wi-Fi" % (age // 60)
    f = feeds[-1]
    t1, h1, t2, h2 = (num(f.get("field%d" % i)) for i in (1, 2, 3, 4))
    pct, chg = num(f.get("field6")), f.get("field7")
    for i, t in ((1, t1), (2, t2)):
        if t is None:
            p["lost%d" % i] = "Sensor %d is not reading, check its wiring" % i
    ts = [x for x in (t1, t2) if x is not None]
    hs = [x for x in (h1, h2) if x is not None]
    t = sum(ts) / len(ts) if ts else None
    h = sum(hs) / len(hs) if hs else None
    if t is not None and t > HOT:
        p["hot"] = "Too hot: %.1f °C" % t
    if t is not None and t < COLD:
        p["cold"] = "Too cold: %.1f °C" % t
    if h is not None and h > HUMID:
        p["humid"] = "Too humid: %.0f %%RH" % h
    if h is not None and h < DRY:
        p["dry"] = "Too dry: %.0f %%RH" % h
    if pct is not None and pct < BAT_LOW and chg != "1":
        p["battery"] = "Battery low: %d %%, plug in the charger" % pct
    return p


def main():
    key, topic = os.environ["TS_READ_KEY"], os.environ["NTFY_TOPIC"]
    url = "https://api.thingspeak.com/channels/%d/feeds.json?api_key=%s&results=20" % (CHANNEL, key)
    feeds = json.load(urllib.request.urlopen(url, timeout=20))["feeds"]
    now = problems(feeds, time.time())
    try:
        with open(STATE) as fh:
            before = json.load(fh)
    except (OSError, ValueError):
        before = {}
    new = [now[k] for k in now if k not in before]
    fixed = [k for k in before if k not in now]
    if new or fixed:
        lines = new + (["Back to normal: " + ", ".join(fixed)] if fixed else [])
        urgent = any(k in ("offline", "battery") for k in now if k not in before)
        req = urllib.request.Request("https://ntfy.sh/" + topic, data="\n".join(lines).encode(), method="POST",
                                     headers={"Title": "Climate", "Priority": "high" if urgent else "default", "Tags": "thermometer"})
        urllib.request.urlopen(req, timeout=20)
        print("sent:", lines)
    else:
        print("no change:", sorted(now))
    with open(STATE, "w") as fh:
        json.dump(now, fh)


if __name__ == "__main__":
    if sys.argv[1:] == ["--selftest"]:
        t0 = 1_800_000_000
        mk = lambda i, **kw: dict({"created_at": datetime.utcfromtimestamp(t0 + i * 3600).isoformat() + "Z", "field1": "22", "field2": "45",
                                   "field3": "22.5", "field4": "44", "field6": "80", "field7": "0"}, **kw)
        ok = [mk(i) for i in range(5)]
        assert problems(ok, t0 + 4 * 3600 + 60) == {}
        assert "offline" in problems(ok, t0 + 8 * 3600)
        assert "offline" in problems(ok[:-1] + [mk(4, field7="1")], t0 + 4 * 3600 + 300)
        assert set(problems(ok[:-1] + [mk(4, field3=None, field6="15")], t0 + 4 * 3600)) == {"lost2", "battery"}
        assert "battery" not in problems(ok[:-1] + [mk(4, field6="15", field7="1")], t0 + 4 * 3600)
        assert set(problems(ok[:-1] + [mk(4, field1="31", field3="32", field2="75", field4="72")], t0 + 4 * 3600)) == {"hot", "humid"}
        print("selftest ok")
    else:
        main()
