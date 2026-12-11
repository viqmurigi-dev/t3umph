"""Decides whether the paper trader needs to be running right now (used by the GitHub Actions workflow).
Prints  run=true|false  and  secs=<how long to run>  to $GITHUB_OUTPUT (or stdout).  Env: NOW (epoch, for testing), FORCE_MIN (run that many minutes regardless)."""
import json, os, sys, time
from datetime import timedelta
import paper_news as pn

LEAD, LOOK, GAP, CAP = 300, 6000, 1800, int(5.6 * 3600)      # LOOK: start the bot when a trade is due within 100 min (GitHub may wake us only hourly, and late)


def windows(now):
    cal = pn.Calendar()
    d = pn.et_date(now)
    w = []
    for c in pn.plan_chains(cal, d - timedelta(days=1), d + timedelta(days=1), True, open_nx=True):
        for s, e in c.slots:
            if c.tf == "1h":
                w.append((s - LEAD - 60, e + 900))          # 15 min after the candle: time for the result (winner) to be published and the trade to settle
            else:                                     # 4h / daily: orders at the start, and the settlement at the end
                w.append((s - LEAD - 60, s + 420))
                w.append((e, e + 300))
    return sorted(w)


def asleep(now):
    """the bot went to sleep on purpose and said when to wake (state.wake_at, 15 min before the next candle)"""
    try:
        w = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "paper_news_state.json"))).get("wake_at")
        return bool(w) and now < int(w)
    except Exception:
        return False


def report_due(now):
    """the daily PnL / rebate report is cut at 00:00 Nairobi time: if that time has passed and the bot has not written it yet, wake it for a minute or two"""
    try:
        st = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "paper_news_state.json")))
        if any(sl.get("status") == "missed" for sl in st.get("slots", {}).values()):
            return False                      # the bot holds the report back while a candle waits to be rebuilt: waking it for the report would only burn runs (it wakes when that candle is over)
        w = st.get("next_cut")
        return bool(w) and now >= int(w)
    except Exception:
        return False


def wake_due(now):
    """the time the bot asked to be woken at (candle, calendar alert, release check) has come, and the bot has not started yet"""
    try:
        w = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "paper_news_state.json"))).get("wake_at")
        return bool(w) and 0 <= now - int(w) < 7200
    except Exception:
        return False


def _state():
    try:
        return json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "paper_news_state.json")))
    except Exception:
        return None


def rebuild_due(now=None):
    """the saved account was made under older rules (it must be archived and replayed from the back-fill date), or candles are still waiting to be rebuilt from the real trades"""
    st = _state()
    if not st:
        return False
    if st.get("rules") != pn.RULES:
        return True
    now = now if now is not None else time.time()
    miss = [(sl.get("start", 0), sid, sl.get("end", 0)) for sid, sl in st.get("slots", {}).items() if sl.get("status") == "missed"]
    if not miss:
        return False
    first = min(miss)
    if now >= first[2] + 120:
        return True                                      # the back-fill goes in time order: it can go on once the FIRST missed candle is over
    # the first missed candle is still RUNNING: it may already be a final hedge (both 55c legs sold), which the rebuild settles early. Look about once an hour (never every 5 minutes)
    return first[0] <= now and now - int(st.get("last_seen") or 0) >= 3000


def decide(now):
    if rebuild_due(now):
        return True, 1800
    if report_due(now):
        return True, 240
    if asleep(now):
        return False, 0
    run, secs = candle_windows(now)
    if wake_due(now):
        return True, max(secs, 900)
    return run, secs


def candle_windows(now):
    ws = windows(now)
    cur = None
    for s, e in ws:
        if e < now:
            continue
        if cur is None:
            if s <= now + LOOK:
                cur = [s, e]
            else:
                break
        elif s <= cur[1] + GAP:
            cur[1] = max(cur[1], e)
        else:
            break
    if cur is None or cur[1] - now < 60:
        return False, 0
    return True, int(min(cur[1] - now, CAP))


if __name__ == "__main__":
    now = int(os.environ.get("NOW") or time.time())
    fm = os.environ.get("FORCE_MIN")
    run, secs = (True, int(float(fm) * 60)) if fm else decide(now)
    out = f"run={'true' if run else 'false'}\nsecs={secs}\n"
    if os.environ.get("GITHUB_OUTPUT"):
        open(os.environ["GITHUB_OUTPUT"], "a").write(out)
    print(out.replace("\n", " "), pn.stamp(now))
