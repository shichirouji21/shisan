import copy
import json
import os
import re
import tempfile
import unittest
from unittest import mock

import live
import verify
from common import Refused, read_text, write_text

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../../..")
AMOUNTS = {"BTC": "0", "ETH": "unavailable", "SOL": "unavailable", "ADA": "0", "DOT": "0", "ATOM": "0", "ALGO": "0", "AVAX": "100"}
NO_STAKE = "staked_principal is set, but no staked position was found; check where the stake is held or, after a full exit, remove the key"
UNREACHED, SLOW, LATE = "could not be reached; check the connection and try again", "did not answer in time; try again", "had not answered when the time limit of the run passed; try again"
BARE = "was not contacted: no trusted certificates found; set SSL_CERT_FILE to a CA bundle"


def table(amounts=AMOUNTS, prices=None, lines=(), rate=True, currency="DKK"):
    """An output in the program's form."""
    price = lambda c: (prices or {}).get(c, "10.00")
    out = ["\u256d\u2500\u256e", "\u2502 coin \u2502 amount \u2502 price %s \u2502 value %s \u2502 reward \u2502" % (currency, currency), "\u251c\u2500\u2524"]
    out += ["\u2502 %s \u2502 %s \u2502 %s \u2502 0.00 \u2502 n/a \u2502" % (c, a, price(c)) for c, a in amounts.items()]
    out += ["\u251c\u2500\u2524", "\u2502 total INCOMPLETE \u2502 6,500.00 \u2502 \u2502", "\u2570\u2500\u256f", ""] + list(lines)
    if rate:
        out += ["1 USD = 6.50 DKK, ECB reference rate of 2026-12-23 via Frankfurter"]
    return "\n".join(out + ["Powered by CoinPaprika"]) + "\n"


STAKES = ("! ETH: " + NO_STAKE, "! SOL: " + NO_STAKE)
EVERY = table(lines=STAKES)
ONE = lambda reason=None, **more: table({"AVAX": "100"}, {"AVAX": "unavailable"} if reason else None, ["! AVAX: CoinPaprika " + reason] if reason else (), rate=False, currency="USD", **more)


def classes(output, status=3, errors=""):
    return {h: k for h, (k, _w) in live.observe(status, output, errors).items()}


def good():
    outputs = (ONE(BARE), ONE(UNREACHED), ONE(), EVERY)
    return {name: live.observe(3, o, "") for name, o in zip(live.RUNS, outputs)}


class Observe(unittest.TestCase):
    def test_every_host_of_the_example(self):
        self.assertEqual(classes(EVERY), dict({h: live.FIGURE for h in live.HOSTS}, **{"ethereum-rpc.publicnode.com": live.ANSWER, "api.mainnet.solana.com": live.ANSWER}))

    def test_the_wordings_of_each_class(self):
        for words, seen in ((UNREACHED, live.NOT_REACHED), (SLOW, live.TIMED_OUT), (LATE, live.TIMED_OUT), (BARE, live.NOT_CONTACTED), ("is limiting requests; wait a few minutes and try again", live.ANSWER),
                            ("answered with HTTP status 503; try again later", live.ANSWER), ("answered with an error; try again later", live.ANSWER)):
            with self.subTest(words):
                self.assertEqual(classes(table(dict(AMOUNTS, ADA="unavailable"), lines=STAKES + ("! ADA: Koios " + words,)))["api.koios.rest"], seen)
                self.assertEqual(classes(ONE(words))["api.coinpaprika.com"], seen)

    def test_a_missing_exchange_rate_shows_nothing_about_the_price_provider(self):
        """The table of the repository's own test of that case: every amount is there, and no price was asked for."""
        for text in (read_text(os.path.join(ROOT, "test/golden/no-rate.txt")), table(prices={c: "unavailable" for c in AMOUNTS}, lines=STAKES + ("! no exchange rate: the Frankfurter service " + UNREACHED,), rate=False)):
            seen = classes(text)
            self.assertEqual(seen["api.coinpaprika.com"], live.NOT_ASKED)
            self.assertIn(seen["api.frankfurter.dev"], (live.NOT_REACHED, live.TIMED_OUT))

    def test_a_row_with_a_figure_and_a_failure_shows_an_answer_and_keeps_the_failure(self):
        lines = STAKES[:1] + ("! SOL: the stake accounts could not be listed: Solana public RPC %s, or name them in staking_address" % UNREACHED,)
        seen, words = live.observe(3, table(dict(AMOUNTS, SOL="12.5 partial"), lines=lines), "")["api.mainnet.solana.com"]
        self.assertEqual(seen, live.FIGURE)
        self.assertTrue(any(UNREACHED in w for w in words))
        self.assertEqual(classes(table(lines=lines))["api.mainnet.solana.com"], live.NOT_REACHED)

    def test_a_reward_without_a_gap_is_judged_as_well(self):
        self.assertEqual(classes(table(lines=STAKES + ("- ATOM reward: PublicNode (Cosmos Hub) " + SLOW,)))["cosmos-rest.publicnode.com"], live.FIGURE)

    def test_a_remark_is_no_evidence(self):
        lines = STAKES + ("- ADA: Koios %s" % UNREACHED,)
        self.assertEqual(classes(table(lines=lines))["api.koios.rest"], live.FIGURE)
        with self.assertRaises(Refused):
            live.observe(3, table(dict(AMOUNTS, ADA="unavailable"), lines=lines), "")

    def test_a_currency_that_is_not_offered_is_an_answer_of_the_rate_source_alone(self):
        seen = classes("", 1, "shisan: the ECB rates have no such currency; choose USD, AUD, DKK\n")
        self.assertEqual({h for h, k in seen.items() if k != live.NOT_ASKED}, {"api.frankfurter.dev"})

    def test_refuses_what_it_does_not_understand(self):
        for name, (status, output, errors) in {
                "nothing": (0, "", ""), "a configuration error": (2, "", "shisan: x"), "an internal error": (4, "", "shisan: internal error"), "words on the other stream": (3, EVERY, "warning"),
                "a new wording": (3, table(lines=STAKES + ("! ADA: Koios is on holiday",)), ""), "the words of another host": (3, table(lines=STAKES + ("! ADA: mempool.space " + UNREACHED,)), ""),
                "a coin that is not in the table": (3, table(lines=STAKES + ("! XRP: Koios " + UNREACHED,)), ""), "no reason for a gap": (3, table(), ""),
                "a new wording about the rate": (3, table(lines=STAKES + ("! no exchange rate: the Frankfurter service sleeps",), rate=False), "")}.items():
            with self.subTest(name), self.assertRaises(Refused):
                live.observe(status, output, errors)


class Judge(unittest.TestCase):
    def verdicts(self, change, probes=None):
        observed = good()
        change(observed)
        return live.judge(observed, probes or {})

    def test_accepts_good_runs(self):
        self.assertEqual(live.judge(good(), {}), [])
        live.check_summary(live.summary(good()))

    def test_an_answer_under_another_ca_is_a_defect(self):
        for run in ("another CA", "no certificates"):
            with self.subTest(run):
                self.assertIn(("DEFECT", "%s: answered all the same: api.coinpaprika.com" % run), self.verdicts(lambda o: o.update({run: live.observe(3, ONE(), "")})))

    def test_the_run_with_another_ca_must_have_tried(self):
        self.assertEqual([k for k, _w in self.verdicts(lambda o: o.update({"another CA": o["no certificates"]}))], ["DEFECT"])
        self.assertEqual([k for k, _w in self.verdicts(lambda o: o.update({"another CA": live.observe(3, ONE(SLOW), "")}))], ["UNUSABLE"])

    def test_no_certificates_must_mean_no_contact(self):
        self.assertEqual([k for k, _w in self.verdicts(lambda o: o.update({"no certificates": live.observe(3, ONE(UNREACHED), "")}))], ["DEFECT"])

    def test_without_the_contrast_the_run_with_another_ca_shows_nothing(self):
        self.assertEqual([k for k, _w in self.verdicts(lambda o: o.update({"the system's CA": live.observe(3, ONE(UNREACHED), "")}))], ["UNUSABLE"])

    def test_a_host_that_is_not_reached_is_judged_by_the_probe(self):
        lost = live.observe(3, table(dict(AMOUNTS, ADA="unavailable"), lines=STAKES + ("! ADA: Koios " + UNREACHED,)), "")
        observed = dict(good(), **{"every host": lost})
        self.assertEqual(live.to_ask(observed), ["api.koios.rest"])
        self.assertEqual(live.judge(observed, {"api.koios.rest": True}), [("DEFECT", "api.koios.rest was not reached, and curl reaches it from here")])
        self.assertEqual(live.judge(observed, {"api.koios.rest": False}), [("UNUSABLE", "api.koios.rest was not reached, by curl neither")])

    def test_a_slow_host_leaves_the_check_unusable_and_is_not_probed(self):
        slow = dict(good(), **{"every host": live.observe(3, table(dict(AMOUNTS, ADA="unavailable"), lines=STAKES + ("! ADA: Koios " + LATE,)), "")})
        self.assertEqual(live.to_ask(slow), [])
        self.assertEqual(live.judge(slow, {}), [("UNUSABLE", "api.koios.rest timed out")])

    def test_a_host_that_was_not_asked_is_a_defect(self):
        def drop(o):
            o["every host"] = live.observe(3, table({c: a for c, a in AMOUNTS.items() if c != "DOT"}, lines=STAKES), "")
        self.assertEqual(self.verdicts(drop), [("DEFECT", "asset-hub-polkadot-rpc.n.dwellir.com was not asked")])

    def test_a_failed_rate_leaves_the_price_provider_to_the_other_run(self):
        observed = good()
        observed["every host"] = live.observe(3, table(prices={c: "unavailable" for c in AMOUNTS}, lines=STAKES + ("! no exchange rate: the Frankfurter service answered with HTTP status 500; try again later",), rate=False), "")
        self.assertEqual(live.judge(observed, {}), [])

    def test_a_summary_with_a_gap_is_refused(self):
        whole = live.summary(good())
        changes = {"a host less": lambda s: s["hosts"].pop("mempool.space"), "a host not reached": lambda s: s["hosts"].update({"mempool.space": live.NOT_REACHED}), "a run less": lambda s: s["runs"].pop(), "more": lambda s: s.update(x=1)}
        for name, change in changes.items():
            with self.subTest(name), self.assertRaises(Refused):
                held = copy.deepcopy(whole)
                change(held)
                live.check_summary(held)
        for held in (None, [], {}, {"runs": list(live.RUNS)}):
            with self.subTest(held), self.assertRaises(Refused):
                live.check_summary(held)


class Runs(unittest.TestCase):
    """The order, the pauses, the environments and the bounds, with stand-ins for the program and for curl."""

    def run_with(self, outputs, probe=lambda _h: True):
        started, pauses, asked = [], [], []

        def start(_program, env, arguments):
            started.append((dict(env), arguments))
            return 3, outputs[len(started) - 1], ""

        def ask(host):
            asked.append(host)
            return probe(host)
        with tempfile.TemporaryDirectory() as d:
            evidence = os.path.join(d, "live.json")
            try:
                end = live.check("/tree", ROOT, d, evidence, start, ask, pauses.append)
            except Refused as e:
                end = str(e)
            return end, started, pauses, asked, json.loads(read_text(evidence))

    def test_four_runs_in_order_with_pauses(self):
        end, started, pauses, asked, evidence = self.run_with((ONE(BARE), ONE(UNREACHED), ONE(), EVERY))
        self.assertEqual(end["runs"], list(live.RUNS))
        self.assertEqual((pauses, asked), ([5, 5, 5], []))
        self.assertEqual([("SSL_CERT_FILE" in e, a) for e, a in started], [(True, []), (True, []), (False, []), (False, ["--currency", "DKK"])])
        self.assertEqual(set(evidence["hosts"]), set(live.HOSTS))
        self.assertNotIn("6,500.00", json.dumps(evidence))

    def test_a_lost_host_is_probed_once_and_the_evidence_is_kept(self):
        lost = table(dict(AMOUNTS, ADA="unavailable"), lines=STAKES + ("! ADA: Koios " + UNREACHED,))
        end, _started, _pauses, asked, evidence = self.run_with((ONE(BARE), ONE(UNREACHED), ONE(), lost))
        self.assertEqual(asked, ["api.koios.rest"])
        self.assertIn("DEFECT: api.koios.rest was not reached", end)
        self.assertEqual(evidence["probes"], {"api.koios.rest": True})

    def test_an_output_that_is_not_understood_ends_it_with_evidence(self):
        end, started, _pauses, _asked, evidence = self.run_with(("nonsense", "", "", ""))
        self.assertIn("no table", end)
        self.assertEqual((len(started), evidence["wrong"][0][0]), (1, "DEFECT"))


class Ends(unittest.TestCase):
    """Real processes in the place of the program. However a run ends, live.json has the run and names the fault."""

    def ends(self, script, limit=60, **more):
        with tempfile.TemporaryDirectory() as d:
            program, evidence = os.path.join(d, "tree", verify.PROGRAM), os.path.join(d, "live.json")
            write_text(program, "#!/bin/sh\n" + script)
            os.chmod(program, 0o755)
            with mock.patch.object(live, "LIMIT", limit), self.assertRaises(Exception) as e:
                live.check(os.path.join(d, "tree"), ROOT, d, evidence, **dict({"probe": lambda _h: True, "sleep": lambda _s: None}, **more))
            return e.exception, json.loads(read_text(evidence))

    def test_a_program_that_hangs_is_a_defect(self):
        error, evidence = self.ends("exec /bin/sleep 30\n", limit=1)
        self.assertIsInstance(error, Refused)
        self.assertEqual(evidence["wrong"], [["DEFECT", "no certificates: the program had not ended after 1 s"]])
        self.assertIn("DEFECT: no certificates: the program had not ended after 1 s", str(error))
        self.assertEqual([(r["run"], r["exit"], r["seconds"] >= 1) for r in evidence["runs"]], [("no certificates", None, True)])

    def test_bytes_that_are_not_UTF_8_are_a_defect(self):
        for where in ("", " >&2"):
            with self.subTest(where):
                error, evidence = self.ends("printf 'ab\\377'%s\n" % where)
                self.assertIsInstance(error, Refused)
                self.assertEqual(evidence["wrong"], [["DEFECT", "no certificates: the program printed bytes that are not UTF-8, the first at 2"]])
                self.assertEqual([r["run"] for r in evidence["runs"]], ["no certificates"])

    def test_an_error_of_the_check_itself_says_nothing_about_the_program(self):
        def broken(*_a):
            raise KeyError("x")
        error, evidence = self.ends("", start=broken)
        self.assertIsInstance(error, KeyError)
        self.assertEqual(evidence["wrong"], [["UNUSABLE", "the check itself failed: KeyError: 'x'"]])
        self.assertEqual([r["run"] for r in evidence["runs"]], ["no certificates"])

    def test_an_interruption_leaves_no_empty_list_of_faults(self):
        def stopped(*_a):
            raise KeyboardInterrupt()
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(KeyboardInterrupt):
                live.check("/tree", ROOT, d, os.path.join(d, "live.json"), stopped)
            self.assertEqual(json.loads(read_text(os.path.join(d, "live.json")))["wrong"], [["UNUSABLE", "the check did not run to its end"]])


class Source(unittest.TestCase):
    """The names, hosts and wordings that the judge goes by are those of the program."""

    def test_hosts_and_names(self):
        http, fetch = (read_text(os.path.join(ROOT, "src/Shisan", f)) for f in ("Http.hs", "Fetch.hs"))
        hosts, names = (dict(re.findall(r"^ +(\w+) -> \"([^\"]+)\"$", part, re.M)) for part in (http.split("name = case p of")[1].split("data Limits")[0], fetch.split("providerName p = case p of")[1].split("-- |")[0]))
        self.assertEqual({(hosts[p], names[p]) for p in hosts}, {(h, n) for h, n, _c in live.CHAINS} | {live.PRICES, live.RATES})

    def test_wordings(self):
        text = read_text(os.path.join(ROOT, "src/Shisan/Fetch.hs")).split("failureText f = case f of")[1].split("type Fetch m")[0]
        said = [w for w in re.findall(r" -> \"([^\"]+)\"", text)]
        self.assertEqual(len(said), 9)
        self.assertEqual({w for w, _k in live.FAILURES}, set(said))
        report = read_text(os.path.join(ROOT, "src/Shisan/Report.hs"))
        for words in live.AFTER_AN_ANSWER + (live.NO_RATE, live.NO_DISCOVERY):
            self.assertIn('"%s"' % words, report)
        self.assertIn('"CoinPaprika has no active coin with the ', read_text(os.path.join(ROOT, "src/Shisan/Market.hs")))


if __name__ == "__main__":
    unittest.main()
