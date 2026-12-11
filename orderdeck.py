#!/usr/bin/env python3
"""
OrderDeck for PR.SOCIAL — order manager for the PR.SOCIAL Public API.

What it does
------------
OrderDeck talks to the official PR.SOCIAL Worker API with YOUR api key and
helps you run your account fleet:

  * list services (platform + action) with reward and open orders
  * link / list / unlink your accounts, see check verdicts
  * see Instagram confirmation states and per-account pace limits
  * take orders (single or batch), see exactly which account must act on
    which target URL, then report completions so you get paid
  * respect every pacing rule of the API (retry_after, empty cooldowns,
    assignment TTL) instead of hammering it
  * keep a local earnings log (earnings.jsonl)

What it does NOT do
-------------------
OrderDeck never logs into Instagram (or any other platform) and never
performs follows/likes by itself. You perform each action with your own
account; OrderDeck shows you the target and reports the completion.
Automating actions on the platforms breaks their rules and gets accounts
banned — this tool stays on the safe side of that line.

Setup
-----
1. Get your API key in the PR.SOCIAL Developer area
   (docs: https://api.pr.social/docs/worker).
2. Put the key in the environment variable PR_SOCIAL_API_KEY, or copy
   config.example.json to config.json and paste the key there.
3. Run:  python3 orderdeck.py services

Try it without a key:  python3 orderdeck.py --demo services

License: sold via PR.SOCIAL Market. Every API request carries the
X-PR-Program header; the API only lets buyers (and the developer) in.
"""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

PROGRAM_CODE = "orderdeck"
PROGRAM_VERSION = "1.0.0"
API_BASE = "https://api.pr.social/api/v1"
CONFIG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")
EARNINGS_LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "earnings.jsonl")

# ---------------------------------------------------------------------------
# Demo data (used with --demo, no key and no network needed)
# ---------------------------------------------------------------------------
DEMO_SERVICES = {
    "services": [
        {"service_id": 5, "name": "Instagram Followers", "platform": "instagram",
         "action": "follow", "reward": 0.002, "available": 132, "delay": 15},
        {"service_id": 6, "name": "Instagram Likes", "platform": "instagram",
         "action": "like", "reward": 0.001, "available": 340, "delay": 15},
        {"service_id": 12, "name": "TikTok Followers", "platform": "tiktok",
         "action": "follow", "reward": 0.001, "available": 8, "delay": 15},
    ]
}
DEMO_ACCOUNTS = {
    "ok": True, "total": 2, "page": 1, "limit": 100,
    "accounts": [
        {"id": 311, "platform": "instagram", "username": "demo_user_one",
         "status": "active", "check_status": "passed", "check_reason": None,
         "followers": 120, "posts": 14, "tasks_completed": 87,
         "last_task_at": "2026-12-10 08:12:44", "linked_at": "2026-11-30 19:04:12"},
        {"id": 312, "platform": "instagram", "username": "demo_user_two",
         "status": "active", "check_status": "pending", "check_reason": None,
         "followers": None, "posts": None, "tasks_completed": 0,
         "last_task_at": None, "linked_at": "2026-12-11 10:00:00"},
    ],
}
DEMO_LIMITS = {
    "ok": True, "limited": True,
    "accounts": [
        {"username": "demo_user_one",
         "like": {"hour": {"used": 3, "cap": 10}, "day": {"used": 21, "cap": 60},
                  "wait": 0, "limit": None},
         "follow": {"hour": {"used": 5, "cap": 10}, "day": {"used": 30, "cap": 60},
                    "wait": 42, "limit": "pace"}},
    ],
    "not_linked": [],
}
DEMO_ORDER = {
    "response": {"id": 217931, "url": "https://www.instagram.com/target_one/",
                 "service_id": 5, "platform": "instagram", "action": "follow",
                 "reward": 0.002, "retry_after": 15}
}


# ---------------------------------------------------------------------------
# API client
# ---------------------------------------------------------------------------
class ApiError(Exception):
    def __init__(self, code, payload):
        super().__init__(code)
        self.code = code
        self.payload = payload or {}


class Client:
    def __init__(self, api_key=None, demo=False):
        self.api_key = api_key
        self.demo = demo

    def call(self, method, path, params=None, body=None):
        """One API call. Returns parsed JSON; raises ApiError on {"error": ...}."""
        if self.demo:
            return self._demo(method, path, params, body)

        params = dict(params or {})
        if path != "/health":
            if not self.api_key:
                raise ApiError("no_api_key", {})
            params["api_token"] = self.api_key
        url = API_BASE + path
        if params:
            url += "?" + urllib.parse.urlencode(params)

        data = None
        headers = {
            "X-PR-Program": f"{PROGRAM_CODE}/{PROGRAM_VERSION}",
            "User-Agent": f"OrderDeck/{PROGRAM_VERSION}",
        }
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"

        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                payload = json.loads(e.read().decode("utf-8"))
            except Exception:
                payload = {"error": f"http_{e.code}"}
            raise ApiError(payload.get("error", f"http_{e.code}"), payload)
        except urllib.error.URLError as e:
            raise ApiError("network_error", {"detail": str(e.reason)})

        if isinstance(payload, dict) and payload.get("error"):
            raise ApiError(payload["error"], payload)
        return payload

    def _demo(self, method, path, params, body):
        time.sleep(0.2)
        if path == "/health":
            return {"ok": True, "service": "PR.SOCIAL Worker API (demo)",
                    "version": "demo", "redis": True}
        if path == "/services":
            return DEMO_SERVICES
        if path == "/accounts":
            return DEMO_ACCOUNTS
        if path == "/accounts/limits":
            return DEMO_LIMITS
        if path == "/accounts/confirm":
            return {"ok": True, "required": True,
                    "accounts": [{"username": "demo_user_two", "state": "none",
                                  "how": "like_task"}],
                    "not_linked": []}
        if path == "/accounts/add":
            names = (body or {}).get("usernames", [])
            return {"ok": True, "platform": (body or {}).get("platform"),
                    "max_accounts": 500, "check_mode": 1, "check_queued": len(names),
                    "added": len(names), "reactivated": 0, "already_yours": 0,
                    "taken": [], "invalid": [], "limit_reached": [],
                    "total_active": len(names)}
        if path == "/accounts/unlink":
            names = (body or {}).get("usernames", [])
            return {"ok": True, "platform": (body or {}).get("platform"),
                    "unlinked": len(names), "not_found": []}
        if path == "/getOrder":
            return DEMO_ORDER
        if path == "/getOrders":
            return {"ok": True, "issued": 2, "ttl": 600,
                    "service_id": (body or {}).get("service_id"),
                    "platform": "instagram", "action": "follow",
                    "orders": [
                        {"order_id": 217931, "url": "https://www.instagram.com/target_one/",
                         "account": "demo_user_one", "reward": 0.002},
                        {"order_id": 218002, "url": "https://www.instagram.com/target_two/",
                         "account": "demo_user_two", "reward": 0.002},
                    ],
                    "skipped": []}
        if path == "/report":
            reports = (body or {}).get("reports", [])
            return {"ok": True, "settled": len(reports),
                    "results": [{"order_id": r["order_id"], "account": r["account"],
                                 "ok": True, "reward": 0.002, "status": "on_check"}
                                for r in reports]}
        if path == "/check":
            return {"ok": True, "reward": 0.002, "status": "on_check"}
        if path in ("/ignore", "/cancel"):
            return {"ok": True}
        raise ApiError("not_found", {})


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def load_api_key():
    key = os.environ.get("PR_SOCIAL_API_KEY", "").strip()
    if key:
        return key
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                return (json.load(f).get("api_key") or "").strip() or None
        except Exception:
            return None
    return None


def money(v):
    try:
        return f"${float(v):.4f}"
    except (TypeError, ValueError):
        return "$?"


def log_earning(kind, order_id, account, reward, status):
    entry = {
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "kind": kind, "order_id": order_id, "account": account,
        "reward": reward, "status": status,
    }
    with open(EARNINGS_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


ERROR_HINTS = {
    "no_api_key": "No API key found. Set PR_SOCIAL_API_KEY or copy "
                  "config.example.json to config.json and paste your key. "
                  "Get a key in the PR.SOCIAL Developer area.",
    "api_token_invalid": "Your API key was rejected (missing, malformed, "
                         "disabled or revoked). Check the key; ask Support "
                         "if it worked before.",
    "program_not_bought": "This account has not bought OrderDeck on "
                          "PR.SOCIAL Market.",
    "program_updates_ended": "This version came out after your updates "
                             "ended. Renew updates or download your version "
                             "from your purchases page.",
    "program_not_on_sale": "OrderDeck is not on sale yet (in review). "
                           "Only the developer and the PR.SOCIAL team pass.",
    "program_removed": "OrderDeck was removed from Market and works for no one.",
    "service_unavailable": "The API is temporarily off. Wait and retry; "
                           "orders and balances are safe.",
    "platform_not_allowed": "Your key does not work this network. Ask "
                            "Support to open it for your key.",
    "account_not_confirmed": "The Instagram account is not confirmed yet: "
                             "its first like task confirms it. "
                             "Run: orderdeck.py confirm",
    "account_check_pending": "Account quality check is still running. "
                             "Wait, then check: orderdeck.py accounts list",
    "account_check_failed": "The account failed the quality check and will "
                            "not receive orders.",
    "service_not_for_software": "This Instagram action cannot be checked by "
                                "the site, so it is not given to software. "
                                "Likes and follows are.",
    "network_error": "Could not reach api.pr.social. Check your connection.",
}


def show_error(err):
    print(f"Error: {err.code}")
    hint = ERROR_HINTS.get(err.code)
    if hint:
        print(" ", hint)
    for field in ("program_url", "purchases_url"):
        if err.payload.get(field):
            print(f"  {field}: {err.payload[field]}")
    if err.payload.get("retry_after") is not None:
        print(f"  retry_after: {err.payload['retry_after']}s")
    if err.payload.get("platforms") is not None:
        print(f"  platforms opened for your key: {err.payload['platforms']}")


def wait_seconds(seconds, label="Waiting"):
    seconds = int(seconds)
    if seconds <= 0:
        return
    print(f"{label} {seconds}s (API pacing)...", flush=True)
    try:
        time.sleep(seconds)
    except KeyboardInterrupt:
        raise


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------
def cmd_health(client, args):
    data = client.call("GET", "/health")
    print(f"API: {data.get('service')}  version {data.get('version')}  "
          f"order engine (redis): {data.get('redis')}")


def fetch_services(client, platform=None):
    data = client.call("GET", "/services")
    services = data.get("services", [])
    if platform:
        services = [s for s in services if s.get("platform") == platform]
    return services


def cmd_services(client, args):
    services = fetch_services(client, args.platform)
    if not services:
        print("No services found.")
        return
    services.sort(key=lambda s: (-(s.get("available") or 0), -(s.get("reward") or 0)))
    print(f"{'ID':>6}  {'Platform':<12} {'Action':<12} {'Reward':>8} {'Open':>6}  Name")
    for s in services:
        print(f"{s.get('service_id'):>6}  {str(s.get('platform')):<12} "
              f"{str(s.get('action')):<12} {money(s.get('reward')):>8} "
              f"{s.get('available', 0):>6}  {s.get('name', '')}")
    print("\nReward is the reference payout; the exact payout is fixed per order.")


def cmd_accounts_list(client, args):
    params = {"page": args.page, "limit": 100}
    if args.platform:
        params["platform"] = args.platform
    if args.status:
        params["status"] = args.status
    data = client.call("GET", "/accounts", params=params)
    accounts = data.get("accounts", [])
    print(f"Total: {data.get('total')}  (page {data.get('page')})")
    for a in accounts:
        print(f"  @{a.get('username')}  [{a.get('platform')}]  {a.get('status')}  "
              f"check={a.get('check_status')}"
              + (f" ({a.get('check_reason')})" if a.get("check_reason") else "")
              + f"  tasks_done={a.get('tasks_completed')}")


def cmd_accounts_add(client, args):
    usernames = [u.strip() for u in args.usernames.split(",") if u.strip()]
    if args.country:
        usernames = [{"username": u, "country": args.country.upper()} for u in usernames]
    # API accepts up to 1000 usernames per call.
    for i in range(0, len(usernames), 1000):
        chunk = usernames[i:i + 1000]
        data = client.call("POST", "/accounts/add",
                           body={"platform": args.platform, "usernames": chunk})
        print(f"added={data.get('added')} reactivated={data.get('reactivated')} "
              f"already_yours={data.get('already_yours')} "
              f"check_queued={data.get('check_queued')} "
              f"total_active={data.get('total_active')}/{data.get('max_accounts')}")
        for field in ("taken", "invalid", "limit_reached", "on_site"):
            if data.get(field):
                print(f"  {field}: {', '.join(map(str, data[field]))}")
        for c in data.get("confirm") or []:
            print(f"  confirm @{c.get('username')}: state={c.get('state')} "
                  f"how={c.get('how')}")


def cmd_accounts_unlink(client, args):
    usernames = [u.strip() for u in args.usernames.split(",") if u.strip()]
    for i in range(0, len(usernames), 1000):
        chunk = usernames[i:i + 1000]
        data = client.call("POST", "/accounts/unlink",
                           body={"platform": args.platform, "usernames": chunk})
        print(f"unlinked={data.get('unlinked')}")
        for field in ("not_found", "checking", "return_needed"):
            if data.get(field):
                print(f"  {field}: {data[field]}")


def cmd_confirm(client, args):
    params = {}
    if args.usernames:
        params["usernames"] = args.usernames
    if args.post:
        params["post"] = "1"
    data = client.call("GET", "/accounts/confirm", params=params)
    if data.get("required") is False:
        print("Instagram accounts need no confirmation right now.")
        return
    for a in data.get("accounts", []):
        line = f"  @{a.get('username')}: state={a.get('state')} how={a.get('how')}"
        if a.get("post_url"):
            line += f"  like this post: {a['post_url']}  before {a.get('until')}"
        if a.get("retry_after"):
            line += f"  retry_after={a['retry_after']}s"
        print(line)
    if data.get("not_linked"):
        print(f"  not_linked: {', '.join(map(str, data['not_linked']))}")


def cmd_limits(client, args):
    params = {}
    if args.usernames:
        params["usernames"] = args.usernames
    data = client.call("GET", "/accounts/limits", params=params)
    if data.get("limited") is False:
        print("Your accounts have no pace limits right now.")
        return
    for a in data.get("accounts", []):
        print(f"  @{a.get('username')}"
              + ("  (warmup week)" if a.get("warmup") else "")
              + (f"  resting until {a['rest_until']}" if a.get("rest_until") else ""))
        for action in ("like", "follow"):
            d = a.get(action) or {}
            hour, day = d.get("hour") or {}, d.get("day") or {}
            print(f"    {action:<7} hour {hour.get('used')}/{hour.get('cap')}  "
                  f"day {day.get('used')}/{day.get('cap')}  "
                  f"wait={d.get('wait')}s"
                  + (f"  limit={d.get('limit')}" if d.get("limit") else ""))
    if data.get("not_linked"):
        print(f"  not_linked: {', '.join(map(str, data['not_linked']))}")


def pick_service(client, args):
    """Resolve --service or let the operator pick from services with open orders."""
    services = fetch_services(client, args.platform)
    if args.service:
        for s in services:
            if s.get("service_id") == args.service:
                return s
        raise ApiError("service_id_invalid", {})
    open_services = [s for s in services if (s.get("available") or 0) > 0]
    if not open_services:
        print("No service has open orders right now.")
        return None
    print("Services with open orders:")
    for i, s in enumerate(open_services, 1):
        print(f"  {i}. [{s.get('service_id')}] {s.get('name')} "
              f"({s.get('platform')} {s.get('action')}) "
              f"{money(s.get('reward'))}  open={s.get('available')}")
    choice = input("Pick a number (Enter = 1): ").strip()
    idx = int(choice) - 1 if choice.isdigit() else 0
    return open_services[max(0, min(idx, len(open_services) - 1))]


def cmd_work(client, args):
    """Interactive single-order loop: take -> act yourself -> report."""
    service = pick_service(client, args)
    if not service:
        return
    account = args.account
    if not account:
        account = input("Account username that will do the actions: ").strip()
    print(f"\nWorking service [{service['service_id']}] {service.get('name')} "
          f"with @{account.lstrip('@')}")
    print("For each order: open the target, do the action with that account,")
    print("then press Enter to report.  i = ignore, c = cancel (broken link), "
          "q = quit.\n")

    done = 0
    earned = 0.0
    while True:
        try:
            data = client.call("GET", "/getOrder", params={
                "service_id": service["service_id"],
                "account_identity": account,
            })
        except ApiError as e:
            if e.code in ("empty", "flood"):
                wait = e.payload.get("retry_after", 60)
                print(f"No order right now ({e.code}).")
                wait_seconds(wait, "Cooling down")
                continue
            if e.code in ("account_limit", "account_paused"):
                wait = e.payload.get("retry_after", 60)
                print(f"Account is at its pace limit ({e.code}).")
                wait_seconds(wait, "Resting account")
                continue
            raise

        order = data.get("response") or {}
        order_id = order.get("id")
        print(f"Order {order_id}: {order.get('action')} -> {order.get('url')}  "
              f"reward {money(order.get('reward'))}  (report within 600s)")
        choice = input("  [Enter]=done & report  i=ignore  c=cancel  q=quit: ").strip().lower()

        if choice == "q":
            client.call("GET", "/ignore", params={
                "order_id": order_id, "account_identity": account})
            print("Order released. Bye.")
            break
        if choice in ("i", "c"):
            path = "/ignore" if choice == "i" else "/cancel"
            client.call("GET", path, params={
                "order_id": order_id, "account_identity": account})
            print("Released." if choice == "i" else "Cancelled (broken link reported).")
            continue

        result = client.call("GET", "/check", params={
            "order_id": order_id, "account_identity": account})
        reward = float(result.get("reward") or order.get("reward") or 0)
        status = result.get("status", "settled")
        done += 1
        earned += reward
        log_earning("single", order_id, account.lstrip("@"), reward, status)
        if status == "on_check":
            print(f"  Reported. Instagram will verify it; paid once seen "
                  f"({money(reward)}). Keep the like/follow in place.")
        else:
            print(f"  Paid {money(reward)} to your PR.SOCIAL balance.")
        print(f"  Session: {done} done, {money(earned)} earned/reported.")

        pause = order.get("retry_after") or service.get("delay") or 15
        wait_seconds(pause, "Pacing pause before next order")


def cmd_batch(client, args):
    """Take a batch of orders, show assignments, report the ones you finished."""
    service = pick_service(client, args)
    if not service:
        return
    try:
        data = client.call("POST", "/getOrders", body={
            "service_id": service["service_id"], "count": args.count})
    except ApiError as e:
        if e.code in ("empty", "flood"):
            print(f"No batch available ({e.code}). "
                  f"Wait {e.payload.get('retry_after', 60)}s before asking again.")
            return
        raise

    orders = data.get("orders", [])
    print(f"Issued {data.get('issued')} assignments "
          f"(report within {data.get('ttl', 600)}s):")
    for i, o in enumerate(orders, 1):
        print(f"  {i:>3}. @{o.get('account')}  {data.get('action')} -> {o.get('url')}  "
              f"{money(o.get('reward'))}  (order {o.get('order_id')})")
    for s in data.get("skipped") or []:
        print(f"  skipped @{s.get('account')}: {s.get('error')} "
              f"limit={s.get('limit')} retry_after={s.get('retry_after')}s")
    if not orders:
        return

    print("\nDo the actions with the assigned accounts, then tell me which "
          "numbers are done.")
    answer = input("Done numbers (e.g. 1,2,5 or 'all', Enter = none): ").strip().lower()
    if not answer:
        print("Nothing reported. Unreported assignments expire after the TTL.")
        return
    if answer == "all":
        chosen = orders
    else:
        idx = {int(x) for x in answer.replace(" ", "").split(",") if x.isdigit()}
        chosen = [o for i, o in enumerate(orders, 1) if i in idx]
    if not chosen:
        print("No valid numbers. Nothing reported.")
        return

    reports = [{"order_id": o["order_id"], "account": o["account"]} for o in chosen]
    # API accepts up to 500 reports per call.
    total_settled = 0
    for i in range(0, len(reports), 500):
        result = client.call("POST", "/report", body={"reports": reports[i:i + 500]})
        total_settled += result.get("settled", 0)
        for r in result.get("results", []):
            if r.get("ok"):
                status = r.get("status", "settled")
                reward = float(r.get("reward") or 0)
                log_earning("batch", r.get("order_id"), r.get("account"),
                            reward, status)
                print(f"  order {r.get('order_id')} @{r.get('account')}: "
                      f"{status} {money(reward)}")
            else:
                print(f"  order {r.get('order_id')} @{r.get('account')}: "
                      f"error {r.get('error')}")
    print(f"Settled in this call: {total_settled}. "
          "Instagram likes/follows show as on_check and are paid once seen.")


def cmd_stats(client, args):
    if not os.path.exists(EARNINGS_LOG):
        print("No earnings logged yet. Work some orders first.")
        return
    total = 0.0
    count = 0
    by_status = {}
    with open(EARNINGS_LOG, "r", encoding="utf-8") as f:
        for line in f:
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                continue
            count += 1
            total += float(e.get("reward") or 0)
            by_status[e.get("status", "?")] = by_status.get(e.get("status", "?"), 0) + 1
    print(f"Logged completions: {count}")
    print(f"Total reward reported: {money(total)}")
    for status, n in sorted(by_status.items()):
        print(f"  {status}: {n}")
    print("Note: on_check rewards are credited once PR.SOCIAL sees the action;")
    print("earnings are frozen 24-48h before they can be withdrawn.")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="orderdeck",
        description="OrderDeck for PR.SOCIAL — manage orders via the official API.")
    parser.add_argument("--demo", action="store_true",
                        help="run with fake data, no API key needed")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("health", help="check API status (no key needed)")

    p = sub.add_parser("services", help="list services with reward and open orders")
    p.add_argument("--platform", help="filter, e.g. instagram")

    p = sub.add_parser("accounts", help="manage linked accounts")
    acc = p.add_subparsers(dest="accounts_command", required=True)
    q = acc.add_parser("list", help="list linked accounts")
    q.add_argument("--platform")
    q.add_argument("--status", choices=["active", "unlinked", "banned"])
    q.add_argument("--page", type=int, default=1)
    q = acc.add_parser("add", help="link accounts (comma-separated usernames)")
    q.add_argument("--platform", required=True)
    q.add_argument("--usernames", required=True)
    q.add_argument("--country", help="two-letter country the accounts work from")
    q = acc.add_parser("unlink", help="unlink accounts (comma-separated usernames)")
    q.add_argument("--platform", required=True)
    q.add_argument("--usernames", required=True)

    p = sub.add_parser("confirm", help="Instagram account confirmation states")
    p.add_argument("--usernames", help="comma-separated; default: all unconfirmed")
    p.add_argument("--post", action="store_true",
                   help="ask for a PR.SOCIAL post to like when no like orders come")

    p = sub.add_parser("limits", help="per-account pace limits (Instagram)")
    p.add_argument("--usernames", help="comma-separated; default: all active")

    p = sub.add_parser("work", help="interactive single-order loop")
    p.add_argument("--service", type=int, help="service_id from 'services'")
    p.add_argument("--platform", default="instagram")
    p.add_argument("--account", help="username that performs the actions")

    p = sub.add_parser("batch", help="take a batch of orders and report completions")
    p.add_argument("--service", type=int, help="service_id from 'services'")
    p.add_argument("--platform", default="instagram")
    p.add_argument("--count", type=int, default=20, help="orders wanted, 1-200")

    sub.add_parser("stats", help="local earnings log summary")

    args = parser.parse_args(argv)
    client = Client(api_key=load_api_key(), demo=args.demo)

    try:
        if args.command == "health":
            cmd_health(client, args)
        elif args.command == "services":
            cmd_services(client, args)
        elif args.command == "accounts":
            if args.accounts_command == "list":
                cmd_accounts_list(client, args)
            elif args.accounts_command == "add":
                cmd_accounts_add(client, args)
            elif args.accounts_command == "unlink":
                cmd_accounts_unlink(client, args)
        elif args.command == "confirm":
            cmd_confirm(client, args)
        elif args.command == "limits":
            cmd_limits(client, args)
        elif args.command == "work":
            cmd_work(client, args)
        elif args.command == "batch":
            cmd_batch(client, args)
        elif args.command == "stats":
            cmd_stats(client, args)
    except ApiError as e:
        show_error(e)
        return 1
    except KeyboardInterrupt:
        print("\nStopped.")
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
