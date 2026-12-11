# OrderDeck for PR.SOCIAL

OrderDeck is an order manager for the official **PR.SOCIAL Public API**.
It helps you run your account fleet without fighting the API by hand:

- **Services** — every platform + action with its reward and open orders
- **Accounts** — link, list and unlink accounts; see quality-check verdicts
- **Confirm** — Instagram confirmation states (first-like exam, post to like)
- **Limits** — per-account pace: hour/day caps and seconds to wait
- **Work** — interactive single-order loop: take an order, see the target,
  do the action with your account, report it, get paid
- **Batch** — take up to 200 assignments at once, report up to 500
  completions in one call
- **Stats** — local earnings log (`earnings.jsonl`)

OrderDeck respects every pacing rule of the API for you: `retry_after`
cooldowns after empty/flood answers, the 600-second assignment TTL, and
the recommended pause between actions on one account.

## What OrderDeck does not do

OrderDeck never logs into Instagram or any other platform and never
performs follows/likes by itself. You perform each action with your own
account; OrderDeck shows you the target and reports the completion.
Automating actions on the platforms breaks their rules and gets accounts
banned — keep your accounts alive and earning.

## Requirements

- Python 3.9+ (no extra packages — standard library only)
- A PR.SOCIAL account with an API key (Developer area;
  docs: https://api.pr.social/docs/worker)
- Works on Windows, Linux and Docker

## Setup

1. Get your API key in the PR.SOCIAL Developer area. Keys start with `prsa_`.
   **Your API key is like a password — never give it to anyone.**
2. Give the key to OrderDeck, either way:
   - Environment variable: `PR_SOCIAL_API_KEY=prsa_...`
   - Or copy `config.example.json` to `config.json` and paste the key there.
3. Link your accounts (once per fleet change):

   ```
   python3 orderdeck.py accounts add --platform instagram --usernames user_one,@user_two
   ```

4. See what work is open:

   ```
   python3 orderdeck.py services --platform instagram
   ```

5. Start working:

   ```
   python3 orderdeck.py work --account user_one
   ```

   For each order you get the target URL and reward. Open it, do the
   action with that account, press **Enter** to report. `i` ignores the
   order, `c` cancels it as a broken link, `q` quits.

## Batch mode (fleets)

```
python3 orderdeck.py batch --service 5 --count 50
```

The server assigns orders to your free eligible accounts. OrderDeck prints
the assignment table (account → target). Do the actions, then enter the
numbers you finished; completions are reported in one call.

## Docker

```
docker build -t orderdeck .
docker run --rm -e PR_SOCIAL_API_KEY=prsa_... orderdeck services
```

## Try the demo (no key needed)

```
python3 orderdeck.py --demo services
python3 orderdeck.py --demo accounts list
python3 orderdeck.py --demo limits
```

## Good to know

- Instagram likes/follows are **paid once seen**: a report answers
  `on_check`, and the reward lands when PR.SOCIAL's check finds the
  action (likes usually within minutes, follows within a few hours).
  Keep the like/follow in place — removing it means no pay.
- A new Instagram account must be **confirmed** first: its first like task
  is the exam. `orderdeck.py confirm` shows the state of each account.
- Private Instagram accounts cannot be checked and get no tasks.
- Each account has a pace (seconds between actions, hourly and daily
  caps, half during its first week). `orderdeck.py limits` shows where
  every account stands; OrderDeck waits instead of flooding the API.
- Earnings are frozen **24–48 hours** before they can be withdrawn.
  If an account is banned or deleted, what it earned since your last
  payout must be returned before you can withdraw — another reason to
  keep accounts clean and within pace.
- One assignment per account at a time, held for 600 seconds. Report or
  release it inside that window.

## Commands

```
orderdeck.py health
orderdeck.py services [--platform instagram]
orderdeck.py accounts list|add|unlink ...
orderdeck.py confirm [--usernames a,b] [--post]
orderdeck.py limits [--usernames a,b]
orderdeck.py work [--service ID] [--account USERNAME]
orderdeck.py batch [--service ID] [--count N]
orderdeck.py stats
```

Version 1.0.0 · Sold via PR.SOCIAL Market · API docs: https://api.pr.social/docs/worker
