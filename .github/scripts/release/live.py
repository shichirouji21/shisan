"""The checks that need the network: whom the unpacked program reaches, and that it trusts the right certificates.

Four runs, at least PAUSE seconds apart, with an environment made from nothing and synthetic addresses only:

  no certificates   SSL_CERT_FILE names no file: the program contacts nobody and says so
  another CA        SSL_CERT_FILE names a valid CA that signed nothing: the price provider is not reached
  the system's CA   SSL_CERT_FILE is not set: the price provider answers; directly after the run before it, so that what
                    differs is whom the program trusts
  every host        the untouched config.example.toml in another currency, so that the source of exchange rates is asked

Each is judged by the program's own words, not by its exit status or by INCOMPLETE, which other causes give as well. A
host that the program did not reach is asked once by curl. When curl reaches it, the program has a defect. When curl does
not either, or the host was too slow, the check is unusable and says nothing about the program. Both fail."""

import os
import re
import subprocess
import time

import runtime
import verify
from common import Refused, read_text, require, write_json

PAUSE = 5
LIMIT = 60  # seconds; the program ends itself after half a minute
CURRENCY = "DKK"

# Host, its name in the program's output, and the coin that is read from it. tests/test_live.py holds these and the
# wordings below against the program's source.
CHAINS = (
    ("mempool.space", "mempool.space", "BTC"),
    ("ethereum-rpc.publicnode.com", "PublicNode (Ethereum)", "ETH"),
    ("api.mainnet.solana.com", "Solana public RPC", "SOL"),
    ("api.koios.rest", "Koios", "ADA"),
    ("asset-hub-polkadot-rpc.n.dwellir.com", "Dwellir (Polkadot Asset Hub)", "DOT"),
    ("cosmos-rest.publicnode.com", "PublicNode (Cosmos Hub)", "ATOM"),
    ("mainnet-api.4160.nodely.dev", "Nodely (Algorand)", "ALGO"),
)
PRICES = ("api.coinpaprika.com", "CoinPaprika")
RATES = ("api.frankfurter.dev", "Frankfurter")
HOSTS = tuple(h for h, _name, _coin in CHAINS) + (PRICES[0], RATES[0])

FIGURE, ANSWER, NOT_REACHED, TIMED_OUT, NOT_CONTACTED, NOT_ASKED = "figure", "worded answer", "not reached", "timed out", "not contacted, no certificates", "not asked"
# What was seen of a host, the strongest first.
STRENGTH = (FIGURE, ANSWER, NOT_REACHED, TIMED_OUT, NOT_CONTACTED, NOT_ASKED)

# How the program words each class of failure (failureText in src/Shisan/Fetch.hs).
FAILURES = (
    ("did not answer in time; try again", TIMED_OUT),
    ("had not answered when the time limit of the run passed; try again", TIMED_OUT),
    ("could not be reached; check the connection and try again", NOT_REACHED),
    ("was not contacted: no trusted certificates found; set SSL_CERT_FILE to a CA bundle", NOT_CONTACTED),
    ("is limiting requests; wait a few minutes and try again", ANSWER),
    ("answered with HTTP status ", ANSWER),
    ("answered with an error; try again later", ANSWER),
    ("sent an answer this version does not understand; try again later or look for a newer version", ANSWER),
    ("sent more data than expected; try again later", ANSWER),
)
# Reasons that the program can only give after the chain's host has answered (src/Shisan/Report.hs).
AFTER_AN_ANSWER = (
    "staked_principal is set, but no staked position was found; check where the stake is held or, after a full exit, remove the key",
    "the position is worth less than staked_principal; subtract what you have withdrawn, or look for an exit in progress, a loss, or stake held elsewhere",
    "set staked_principal in the configuration to see the reward",
)
NO_RATE = "no exchange rate: the Frankfurter service "
NO_DISCOVERY = "the stake accounts could not be listed: "


# ------------------------------------------------------------------ calculations: what one output shows

def failure_of(text, name):
    """The class of `NAME WORDING` at the start of a text, or None."""
    if text.startswith(name + " "):
        for words, seen in FAILURES:
            if text[len(name) + 1:].startswith(words):
                return seen
    return None


def rows(output):
    """{coin: [cells]} of the table, without its head and its total."""
    found, head = {}, None
    for line in output.splitlines():
        if line.startswith("\u2502"):
            cells = [c.strip() for c in line.strip("\u2502").split("\u2502")]
            if head is None:
                head = cells
            elif not cells[0].startswith("total"):
                require(len(cells) == len(head) and cells[0] not in found, "the table has the row %r" % cells)
                found[cells[0]] = dict(zip(head, cells))
    require(head and head[:2] == ["coin", "amount"] and head[2].startswith("price ") and found, "there is no table in the output")
    return found


def is_figure(cell):
    return bool(re.match(r"<?\d", cell))


def observe(status, output, errors):
    """What a run shows of each host: {host: (class, [words])}. Refuses an output that it does not understand, since a
    line that is passed over could be the one that matters."""
    if (status, output) == (1, "") and errors.startswith("shisan: the ECB rates have no such currency; choose USD, "):
        # The source of the rates answered, and nobody else was asked.
        return {h: (ANSWER, ["does not offer the currency"]) if h == RATES[0] else (NOT_ASKED, []) for h in HOSTS}
    require(status in (0, 3) and errors == "", "the program ended with status %s: %s" % (status, errors[-300:]))
    table = rows(output)
    seen = {h: [] for h in HOSTS}
    host_of = {coin: (h, name) for h, name, coin in CHAINS}

    for coin, row in table.items():
        if coin in host_of and is_figure(row["amount"]):
            seen[host_of[coin][0]].append((FIGURE, "a figure"))
        price = next(v for k, v in row.items() if k.startswith("price "))
        if is_figure(price):
            seen[PRICES[0]].append((FIGURE, "a price"))
    for line in output.splitlines():
        if re.match(r"1 USD = [\d.,]+ [A-Z]{3}, ECB reference rate of \d{4}-\d\d-\d\d via Frankfurter$", line):
            seen[RATES[0]].append((FIGURE, "a rate"))
        if not line.startswith(("! ", "- ")):
            continue
        text = line[2:]
        if text.startswith(NO_RATE):
            kind = failure_of(RATES[1] + " " + text[len(NO_RATE):], RATES[1])
            require(kind, "words that this check does not know: %r" % line)
            seen[RATES[0]].append((kind, text))
            continue
        found = re.match(r"([A-Z0-9]+)( reward)?: (.*)$", text)
        require(found and found.group(1) in table, "words that this check does not know: %r" % line)
        if line.startswith("- ") and not found.group(2):
            continue  # a remark about a figure, which is no reason for a gap and shows nothing of a host
        coin, reason = found.group(1), found.group(3)
        priced = failure_of(reason, PRICES[1])
        if priced:
            seen[PRICES[0]].append((priced, reason))
        elif reason.startswith("CoinPaprika has no active coin with the "):
            seen[PRICES[0]].append((ANSWER, reason))
        else:
            require(coin in host_of, "words that this check does not know: %r" % line)
            host, name = host_of[coin]
            kind = ANSWER if reason in AFTER_AN_ANSWER else failure_of(reason[len(NO_DISCOVERY):] if reason.startswith(NO_DISCOVERY) else reason, name)
            require(kind, "words that this check does not know: %r" % line)
            seen[host].append((kind, reason))
    for coin, (host, _name) in host_of.items():
        require(coin not in table or seen[host], "%s has no figure and no reason" % coin)
    return {h: (min((k for k, _w in s), key=STRENGTH.index, default=NOT_ASKED), sorted({w for _k, w in s})) for h, s in seen.items()}


# ------------------------------------------------------------------ calculations: what the runs mean

RUNS = ("no certificates", "another CA", "the system's CA", "every host")


def to_ask(observed):
    """The hosts that curl has to be asked about: those that the program tried to reach and did not."""
    best = reach(observed)
    return [h for h in HOSTS if best[h][0] == NOT_REACHED]


def reach(observed):
    """The strongest that the two runs with the system's certificates show of each host."""
    runs = [observed[r] for r in ("the system's CA", "every host")]
    return {h: min((r[h] for r in runs), key=lambda o: STRENGTH.index(o[0])) for h in HOSTS}


def judge(observed, probes):
    """What is wrong, as ("DEFECT" or "UNUSABLE", why); nothing when all is well. `probes` says of a host whether curl
    reached it."""
    wrong = []
    price = lambda run: observed[run][PRICES[0]][0]
    for run in ("no certificates", "another CA"):
        answered = sorted(h for h in HOSTS if observed[run][h][0] in (FIGURE, ANSWER))
        if answered:
            wrong.append(("DEFECT", "%s: answered all the same: %s" % (run, ", ".join(answered))))
    if price("no certificates") != NOT_CONTACTED:
        wrong.append(("DEFECT", "no certificates: the price provider was %s" % price("no certificates")))
    if price("another CA") in (NOT_CONTACTED, NOT_ASKED):
        wrong.append(("DEFECT", "another CA: the price provider was %s" % price("another CA")))
    if price("another CA") == TIMED_OUT:
        wrong.append(("UNUSABLE", "another CA: the price provider timed out, which says nothing about trust"))
    if price("the system's CA") not in (FIGURE, ANSWER) and reach(observed)[PRICES[0]][0] in (FIGURE, ANSWER):
        wrong.append(("UNUSABLE", "the system's CA: the price provider was %s right after the run with another CA, so that run shows nothing" % price("the system's CA")))
    for host, (seen, _words) in reach(observed).items():
        if seen in (NOT_ASKED, NOT_CONTACTED):
            wrong.append(("DEFECT", "%s was %s" % (host, seen)))
        elif seen == TIMED_OUT:
            wrong.append(("UNUSABLE", "%s timed out" % host))
        elif seen == NOT_REACHED:
            wrong.append(("DEFECT", "%s was not reached, and curl reaches it from here" % host) if probes[host] else ("UNUSABLE", "%s was not reached, by curl neither" % host))
    return wrong


def summary(observed):
    """What a receipt says of these checks."""
    return {"runs": list(RUNS), "hosts": {h: o[0] for h, o in reach(observed).items()}}


def check_summary(held):
    """Refuses a summary that does not show every run and every host reached."""
    require(isinstance(held, dict) and set(held) == {"runs", "hosts"} and held["runs"] == list(RUNS), "the live runs")
    require(isinstance(held["hosts"], dict) and set(held["hosts"]) == set(HOSTS) and all(s in (FIGURE, ANSWER) for s in held["hosts"].values()), "the hosts that were reached")


# ------------------------------------------------------------------ actions

def curl_reaches(host):
    """One question to a host by another client. Whatever it answers, it was reached."""
    p = subprocess.run(["/usr/bin/env", "-i", "PATH=/usr/bin:/bin", "curl", "-q", "-sS", "-o", "/dev/null", "--proto", "=https", "--connect-timeout", "10", "--max-time", "20", "https://%s/" % host],
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return p.returncode == 0


def start(program, env, arguments):
    """One run of the program. That it hangs or prints something else than text is its own fault, and no error of this check."""
    try:
        p = subprocess.run(["/usr/bin/env", "-i"] + ["%s=%s" % kv for kv in sorted(env.items())] + [program] + arguments, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=LIMIT)
        return p.returncode, p.stdout.decode("utf-8"), p.stderr.decode("utf-8")
    except subprocess.TimeoutExpired:
        raise Refused("the program had not ended after %d s" % LIMIT)
    except UnicodeDecodeError as e:
        raise Refused("the program printed bytes that are not UTF-8, the first at %d" % e.start)


def check(tree, checkout, scratch, evidence, start=start, probe=curl_reaches, sleep=time.sleep):
    """The four runs on this machine. The evidence is written whatever they show and names what is wrong, a run that did
    not end too; it has classes and the program's own words, and no amounts."""
    program = os.path.join(tree, verify.PROGRAM)
    one = runtime.Scene(scratch, "live-one-price", runtime.ONE_PRICE)
    every = runtime.Scene(scratch, "live-every-host", read_text(os.path.join(checkout, "config.example.toml")))
    runs = {"no certificates": (dict(one.env, SSL_CERT_FILE=os.path.join(one.dir, "no-such-file")), []),
            "another CA": (dict(one.env, SSL_CERT_FILE=runtime.OTHER_CA), []),
            "the system's CA": (one.env, []),
            "every host": (every.env, ["--currency", CURRENCY])}
    observed, record, probes = {}, {"runs": [], "probes": {}, "wrong": [("UNUSABLE", "the check did not run to its end")]}, {}
    try:
        for number, name in enumerate(RUNS):
            if number:
                sleep(PAUSE)
            env, arguments = runs[name]
            began = time.time()
            entry = {"run": name, "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(began)), "seconds": None, "exit": None}
            record["runs"].append(entry)
            try:
                entry["exit"], output, errors = start(program, env, arguments)
            finally:
                entry["seconds"] = round(time.time() - began, 1)
            observed[name] = observe(entry["exit"], output, errors)
            entry["hosts"] = {h: {"class": k, "words": w} for h, (k, w) in observed[name].items() if k != NOT_ASKED}
        for host in to_ask(observed):
            probes[host] = record["probes"][host] = probe(host)
        record["hosts"] = {h: o[0] for h, o in reach(observed).items()}
        record["wrong"] = judge(observed, probes)
    except Refused as e:
        # Only the program can cause these: `observe` and `start` refuse what it did.
        record["wrong"] = [("DEFECT", "%s: %s" % (record["runs"][-1]["run"], e))]
    except Exception as e:
        record["wrong"] = [("UNUSABLE", "the check itself failed: %s: %s" % (type(e).__name__, e))]
        raise
    finally:
        write_json(evidence, record)
    require(not record["wrong"], "the live checks failed: %s" % "; ".join("%s: %s" % w for w in record["wrong"]))
    return summary(observed)
