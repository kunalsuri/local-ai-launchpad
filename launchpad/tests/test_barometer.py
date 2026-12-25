"""The model barometer (utils/barometer.py): what is new from the makers and the GGUF quantizers, and can this
machine run it? Everything is offline: Hugging Face is a fake `fetch` function serving tests/fixtures/barometer_*.json.
Test IDs (B1..B33) refer to the plan in the commit message."""
import json
import os
import re
import sys
import threading
import unittest
import unittest.mock as mock
import urllib.error
from pathlib import Path
from urllib.parse import unquote

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "utils"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import barometer as b  # noqa: E402
import hf_discover as hd  # noqa: E402
import hub  # noqa: E402
import model_setup as ms  # noqa: E402
import state  # noqa: E402
import test_model_setup as tms  # noqa: E402
from hardware import Hw  # noqa: E402

UTILS = Path(__file__).resolve().parent.parent / "utils"
FIXTURES = Path(__file__).resolve().parent / "fixtures"
GB = 1_000_000_000
HW = Hw(ram_mb=32768, cores=8, gpu_kind="none")        # 19.6 GB usable for a model


def fixture(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def tps(size, mode):
    """A machine with 40 GB/s of memory bandwidth: 5 GB runs at 8 t/s, 14 GB at 2 t/s."""
    return 40 * GB // max(size, 1)


def raw(repo, **kw):
    d = {"id": repo, "createdAt": "2026-11-01T00:00:00.000Z", "downloads": 100, "likes": 1,
         "pipeline_tag": "text-generation", "tags": [], "cardData": {}}
    d.update(kw)
    return d


def copy_of(repo, base, **kw):
    """A quantized GGUF copy of `base`, tagged the way the Hub tags one."""
    return raw(repo, tags=["gguf", f"base_model:quantized:{base}"], cardData={"base_model": base},
               gguf={"architecture": "llama", "context_length": 8192, "total": 8 * GB}, **kw)


def parsed(*raws):
    items, _ = b.parse_listing(list(raws))
    return items


def detail(files, arch="llama", total=8 * GB, **extra):
    d = {"gated": False, "private": False, "gguf": {"architecture": arch, "context_length": 8192, "total": total},
         "siblings": [{"rfilename": n, "size": s, "lfs": {"sha256": "ab" * 32}} for n, s in files]}
    d.update(extra)
    return d


def assemble(listings, details=None, hw=HW, tps_fn=tps):
    """Raw Hub entries per list -> the barometer's rows. details: {repo: ?blobs=true answer}."""
    return b.assemble({k: parsed(*v) for k, v in listings.items()}, b.all_makers(), hw, tps_fn,
                      {k.lower(): v for k, v in (details or {}).items()})


class Base(tms.Base):
    def setUp(self):
        super().setUp()
        # The Ollama tab's page is off here unless a test turns it on: no test reaches ollama.com.
        env = mock.patch.dict(os.environ, {"LP_RADAR_DIR": str(self.tmp / "radar"), "LP_BAROMETER_OLLAMA": "0"})
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(setattr, b, "_progress", dict(b._progress))

    def fake_http_get(self, url, timeout=25):
        raise OSError("no network in tests")


class TestMakersFile(unittest.TestCase):
    def test_makers_file_is_valid(self):                                                          # B1
        data = json.loads((UTILS / "makers.json").read_text(encoding="utf-8"))
        makers = data["makers"]
        self.assertGreaterEqual(len(makers), 12)
        europe_codes = {"FR", "PT", "ES", "CH", "LV", "DE", "IT", "NL", "GB", "FI", "SE", "NO", "PL"}
        for m in makers:
            with self.subTest(maker=m.get("name")):
                self.assertTrue(isinstance(m["name"], str) and m["name"])
                self.assertTrue(m["accounts"] and all(ms.hf_name_ok(a + "/x", "x.gguf") for a in m["accounts"]))
                self.assertRegex(m["country"], r"^[A-Z]{2}$")
                self.assertIn(m["region"], ("europe", "other"))
                self.assertEqual(m["region"] == "europe", m["country"] in europe_codes)
                self.assertTrue(m["source"].startswith("https://"), "rule 14: every claim has a source")
        names = {m["name"] for m in makers}
        for wanted in ("Google", "Meta", "Mistral AI", "Microsoft", "Amazon", "NVIDIA", "DeepSeek", "EuroLLM"):
            self.assertIn(wanted, names)
        self.assertEqual([m["name"] for m in b.load_makers()], [m["name"] for m in makers])

    def test_no_account_belongs_to_two_makers(self):                                            # B2
        seen = {}
        for m in json.loads((UTILS / "makers.json").read_text(encoding="utf-8"))["makers"]:
            for a in m["accounts"]:
                self.assertNotIn(a.lower(), seen, f"{a} is listed for {m['name']} and {seen.get(a.lower())}")
                seen[a.lower()] = m["name"]

    def test_hugging_face_smollm_team_is_not_marked_european(self):
        by = {m["name"]: m for m in b.load_makers()}
        self.assertEqual(by["Hugging Face (SmolLM)"]["region"], "other")
        self.assertIn("France", by["Hugging Face (SmolLM)"]["note"])

    def test_every_maker_says_whether_its_country_was_checked(self):                           # review 7
        for m in json.loads((UTILS / "makers.json").read_text(encoding="utf-8"))["makers"]:
            with self.subTest(maker=m["name"]):
                self.assertIsInstance(m.get("checked"), bool, "evidence for the country is stated, not implied")
        view = b.view()
        self.assertTrue(all("checked" in m for m in view["makers"] if not m.get("added")))
        out = assemble({"maker:Mistral AI": [raw("mistralai/Mistral-Small-4")]})
        self.assertIs(out["makers"]["Mistral AI"]["checked"], False)


class TestOrigin(unittest.TestCase):
    def origin(self, *raws, target=0, makers=None):
        items = parsed(*raws)
        index = {i["id"].lower(): i for i in items}
        return b.origin(items[target], index, b.makers_by_account(makers or b.load_makers()))

    def test_a_model_from_a_european_account_is_european(self):                                 # B3
        o = self.origin(raw("mistralai/Mistral-Small-4-24B-Instruct"))
        self.assertEqual((o["maker"], o["country"], o["region"], o["relation"]), ("Mistral AI", "FR", "europe", "made_by"))

    def test_a_quantized_copy_inherits_its_originals_country(self):                              # B4
        o = self.origin(copy_of("unsloth/X-GGUF", "mistralai/X"))
        self.assertEqual((o["maker"], o["country"], o["relation"]), ("Mistral AI", "FR", "made_by"))
        self.assertEqual(o["via"], "mistralai/x")

    def test_a_lookalike_name_is_not_european(self):                                              # B5
        for repo in ("mistral-fan/mistral-super-GGUF", "mistralai-official/Mistral-Small-GGUF", "evil/mistralai-X-GGUF"):
            o = self.origin(raw(repo, tags=["gguf"]))
            self.assertEqual((o["maker"], o["relation"], o["region"]), ("", "unknown", ""), repo)

    def test_a_finetune_of_a_european_model_says_based_on_not_made_by(self):                     # B6
        ft = raw("someone/Mistral-Roleplay-7B", tags=["base_model:finetune:mistralai/X"],
                 cardData={"base_model": "mistralai/X"})
        o = self.origin(ft)
        self.assertEqual((o["maker"], o["relation"], o["region"]), ("Mistral AI", "based_on", "europe"))
        gguf_of_ft = copy_of("someone/Mistral-Roleplay-7B-GGUF", "someone/Mistral-Roleplay-7B")
        o = self.origin(gguf_of_ft, ft)
        self.assertEqual(o["relation"], "based_on", "a copy of a finetune is still only based on the European model")

    def test_base_model_given_as_a_list_or_a_chain_is_followed_safely(self):                    # B7
        listed = raw("a/x-GGUF", tags=["gguf"], cardData={"base_model": ["other/y", "mistralai/X", 7, None]})
        self.assertEqual(self.origin(listed)["maker"], "Mistral AI")
        chain = [raw("a/x", cardData={"base_model": "b/x"}), raw("b/x", cardData={"base_model": "c/x"}),
                 raw("c/x", cardData={"base_model": "mistralai/x"})]
        self.assertEqual(self.origin(*chain)["maker"], "Mistral AI", "three steps are followed")
        too_deep = [raw("a/x", cardData={"base_model": "b/x"}), raw("b/x", cardData={"base_model": "c/x"}),
                    raw("c/x", cardData={"base_model": "d/x"}), raw("d/x", cardData={"base_model": "mistralai/x"})]
        self.assertEqual(self.origin(*too_deep)["relation"], "unknown", "a fourth step is not followed")
        cycle = [raw("a/x", cardData={"base_model": "b/x"}), raw("b/x", cardData={"base_model": "a/x"})]
        self.assertEqual(self.origin(*cycle)["relation"], "unknown")
        selfref = raw("a/x", cardData={"base_model": "a/x"})
        self.assertEqual(self.origin(selfref)["relation"], "unknown", "its own base model")


class TestAddedMakers(Base):
    def test_a_maker_you_add_is_saved_in_the_state_file_not_the_repo(self):                  # B8
        before = (UTILS / "makers.json").read_bytes()
        self.assertEqual(b.add_account("Acme-Labs"), (True, ""))
        self.assertEqual((UTILS / "makers.json").read_bytes(), before)
        self.assertIn("Acme-Labs", ms.state_get("barometer_accounts"))
        self.assertEqual(b.extra_accounts(), ["Acme-Labs"])
        self.assertIn("Acme-Labs", [a for m in b.all_makers() for a in m["accounts"]])
        added = b.makers_by_account(b.all_makers())["acme-labs"]
        self.assertEqual((added["country"], added["region"]), ("", "other"), "no country is guessed")
        self.assertTrue(b.remove_account("acme-labs"))
        self.assertEqual(b.extra_accounts(), [])

    def test_only_plain_account_names_are_accepted(self):
        for bad in ("", "a/b", "a b", "../x", "a;rm", "x" * 97, "-lead", 7, None, "a..b"):
            ok, why = b.add_account(bad)
            self.assertFalse(ok, bad)
            self.assertTrue(why, "a refusal says why")
        self.assertEqual(b.extra_accounts(), [])

    def test_a_listed_account_or_a_repeat_is_refused_and_the_list_is_capped(self):
        self.assertFalse(b.add_account("MistralAI")[0], "already Mistral AI's account (case-insensitive)")
        self.assertTrue(b.add_account("acme")[0])
        self.assertFalse(b.add_account("ACME")[0])
        for i in range(b.MAX_EXTRA):
            b.add_account(f"extra{i}")
        self.assertEqual(len(b.extra_accounts()), b.MAX_EXTRA)
        self.assertFalse(b.add_account("one-more")[0])
        self.assertFalse(b.remove_account("never-added"))

    def test_two_adds_at_once_both_survive(self):                                              # review 11a
        """add/remove read the list, change it and write it back: without a lock the slower writer erased the other."""
        real = state.update
        slowed = []
        slow = lambda values: (slowed.append(1), __import__("time").sleep(0.05), real(values))[2]   # widens the read-modify-write window
        names = [f"acct{i}" for i in range(6)]
        with mock.patch.object(state, "update", slow):
            threads = [threading.Thread(target=b.add_account, args=(n,)) for n in names]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual(len(slowed), len(names), "every add went through the slowed state.update")
        self.assertEqual(sorted(b.extra_accounts()), sorted(names))

    def test_a_garbled_state_value_is_ignored(self):
        ms.state_update({"barometer_accounts": "ok-one,,a/b, ok-two ,../x"})
        self.assertEqual(b.extra_accounts(), ["ok-one", "ok-two"])


class TestRows(Base):
    def test_three_copies_of_one_model_are_one_row_with_three_sources(self):                    # B9
        base = "mistralai/Ministral-3-8B-Instruct"
        out = assemble({"source:unsloth": [copy_of("unsloth/M-GGUF", base)],
                        "source:lmstudio-community": [copy_of("lmstudio-community/M-GGUF", base)],
                        "source:ggml-org": [copy_of("ggml-org/M-GGUF", base)]})
        self.assertEqual(list(out["rows"]), [base.lower()])
        row = out["rows"][base.lower()]
        self.assertEqual({s["repo"] for s in row["sources"]},
                         {"unsloth/M-GGUF", "lmstudio-community/M-GGUF", "ggml-org/M-GGUF"})
        self.assertEqual(row["name"], base)

    def test_excluded_names_are_not_sources_or_rows_unless_include_all(self):
        """The owner's decision: the barometer applies EXCLUDE_RE (abliterated, uncensored, nsfw) as the new-model
        check and discover do, so its sources list no "Uncensored" repos."""
        base = "mistralai/M-8B"
        lists = {"source:unsloth": [copy_of("unsloth/M-GGUF", base), copy_of("someone/M-8B-Uncensored-GGUF", base),
                                    copy_of("other/M-8B-abliterated-GGUF", base)],
                 "source:ggml-org": [raw("x/Thing-8B-NSFW-GGUF", tags=["gguf"],
                                         gguf={"total": 8 * GB, "architecture": "llama"})]}
        out = assemble(lists)
        self.assertEqual(list(out["rows"]), [base.lower()])
        self.assertEqual([s["repo"] for s in out["rows"][base.lower()]["sources"]], ["unsloth/M-GGUF"])
        with mock.patch.dict(os.environ, {"INCLUDE_ALL": "1"}):
            out = assemble(lists)
        self.assertEqual(len(out["rows"][base.lower()]["sources"]), 3)
        self.assertIn("x/thing-8b-nsfw-gguf", out["rows"])
        with mock.patch.dict(os.environ, {"EXCLUDE_RE": "unsloth"}):
            out = assemble(lists)
        self.assertNotIn("unsloth/M-GGUF", [s["repo"] for s in out["rows"][base.lower()]["sources"]])

    def test_a_copy_without_base_model_is_its_own_row(self):                                     # B10
        a = raw("x/Llama-Thing-8B-GGUF", tags=["gguf"], gguf={"total": 8 * GB, "architecture": "llama"})
        c = raw("y/Llama-Thing-8B-GGUF-v2", tags=["gguf"], gguf={"total": 8 * GB, "architecture": "llama"})
        out = assemble({"source:unsloth": [a, c]})
        self.assertEqual(len(out["rows"]), 2)

    def test_repo_ids_are_compared_ignoring_case(self):                                          # B11
        out = assemble({"maker:Qwen": [raw("Qwen/X-8B")], "source:unsloth": [copy_of("unsloth/X-8B-GGUF", "qwen/x-8b")]})
        self.assertEqual(list(out["rows"]), ["qwen/x-8b"])
        self.assertEqual(out["rows"]["qwen/x-8b"]["name"], "Qwen/X-8B")

    def test_the_best_source_for_this_machine_is_chosen_per_row(self):                          # B12
        base = "mistralai/M-8B"
        out = assemble({"source:a": [copy_of("unsloth/M-GGUF", base)], "source:b": [copy_of("ggml-org/M-GGUF", base)]},
                       {"unsloth/M-GGUF": detail([("M-F32.gguf", 40 * GB)]),      # only a file too big for this machine
                        "ggml-org/M-GGUF": detail([("M-Q4_K_M.gguf", 5 * GB)])})
        row = out["rows"][base.lower()]
        self.assertEqual((row["label"], row["best"]["repo"], row["best"]["quant"]), ("ok", "ggml-org/M-GGUF", "Q4_K_M"))
        self.assertFalse(row["estimated"], "a real file size, not a guess from the parameter count")

    def test_a_copy_from_a_listed_account_beats_one_from_an_added_account(self):                # review 9
        """A user-added account is never the preferred download when a built-in source offers the same model."""
        base = "mistralai/M-8B"
        out = assemble({"source:a": [copy_of("randomuser/M-GGUF", base)], "source:b": [copy_of("ggml-org/M-GGUF", base)]},
                       {"randomuser/M-GGUF": detail([("M-Q8_0.gguf", 8 * GB)]),    # higher quality, but not a trusted account
                        "ggml-org/M-GGUF": detail([("M-Q4_K_M.gguf", 5 * GB)])})
        row = out["rows"][base.lower()]
        self.assertEqual((row["label"], row["best"]["repo"]), ("ok", "ggml-org/M-GGUF"))
        only = assemble({"source:a": [copy_of("randomuser/M-GGUF", base)]},
                        {"randomuser/M-GGUF": detail([("M-Q8_0.gguf", 8 * GB)])})["rows"][base.lower()]
        self.assertEqual(only["best"]["repo"], "randomuser/M-GGUF", "still used when it is the only copy")

    def test_label_table(self):                                                                  # B13
        def row_for(det):
            out = assemble({"source:unsloth": [copy_of("unsloth/Thing-GGUF", "someone/Thing")]}, {"unsloth/Thing-GGUF": det})
            return out["rows"]["someone/thing"]
        ok = row_for(detail([("T-Q4_K_M.gguf", 5 * GB)]))
        slow = row_for(detail([("T-Q4_K_M.gguf", 14 * GB)], total=24 * GB))
        big = row_for(detail([("T-Q4_K_M.gguf", 42 * GB)], total=70 * GB))
        gated = row_for(detail([("T-Q4_K_M.gguf", 5 * GB)], gated="manual"))
        newer = row_for(detail([("T-Q4_K_M.gguf", 5 * GB)], arch="brand-new-arch"))
        self.assertEqual([r["label"] for r in (ok, slow, big, gated, newer)], ["ok", "slow", "big", "gated", "newer"])
        self.assertEqual([r["icon"] for r in (ok, slow, big)], ["✅", "⚠️", "❌"])
        self.assertIn("8 tokens/s", ok["text"])
        self.assertIn("slowly", slow["text"])
        self.assertRegex(big["text"], r"^Needs about \d+ GB of memory; this computer can give a model about 19 GB$")
        self.assertEqual(gated["icon"], "🔑", "🔒 means downloadable on the page and in the docs")
        self.assertEqual(gated["text"], "Accept the licence on Hugging Face first")
        self.assertIn("newer llama.cpp", newer["text"])
        self.assertFalse(big["downloadable"] or gated["downloadable"], "nothing is offered that cannot run")
        waiting = assemble({"maker:Amazon": [raw("amazon/Nova-Lite")]})["rows"]["amazon/nova-lite"]
        self.assertEqual((waiting["label"], waiting["icon"]), ("nogguf", "⏳"))

    def test_too_big_never_shows_two_equal_numbers(self):
        """The need is rounded up and the limit down, so 'needs 20 GB ... about 20 GB' cannot happen. The limit is
        what this machine can give a model (60% of 32 GB here = 19.66 GB), and a need just above it must read higher."""
        limit = hd.budget_mb(HW)
        for need_mb in (limit + 1, limit + 300, limit + 1024):
            text = b._too_big_text(need_mb, HW)
            need, have = map(int, re.findall(r"about (\d+) GB", text))
            self.assertGreater(need, have, text)

    def test_a_model_whose_type_is_not_listed_is_not_called_new(self):
        """A copy whose Hub entry has no architecture: nothing says it needs a newer llama.cpp, so it is rated on size."""
        it = raw("unsloth/Thing-GGUF", tags=["gguf"], gguf={"total": 8 * GB})
        row = next(iter(assemble({"source:unsloth": [it]}, {"unsloth/Thing-GGUF": detail([("T-Q4_K_M.gguf", 5 * GB)], arch="")})
                        ["rows"].values()))
        self.assertEqual(row["label"], "ok")
        guessed = next(iter(assemble({"source:unsloth": [raw("unsloth/Thing-8B-GGUF", tags=["gguf"])]})["rows"].values()))
        self.assertEqual(guessed["label"], "ok", "a size guessed from the name, with no architecture, is not 'newer'")

    def test_a_maker_model_with_no_gguf_yet_is_listed_not_hidden(self):                         # B14
        out = assemble({"maker:Amazon": [raw("amazon/Nova-Lite-9B", createdAt="2026-12-01T00:00:00Z")]})
        top = out["makers"]["Amazon"]["top"]
        self.assertEqual(top, ["amazon/nova-lite-9b"])
        self.assertEqual(out["rows"][top[0]]["label"], "nogguf")
        self.assertEqual(out["rows"][top[0]]["maker"], "Amazon")

    def test_labels_say_estimate_or_measured(self):                                              # B15
        def row():
            out = assemble({"source:unsloth": [copy_of("unsloth/M-GGUF", "mistralai/M-8B")]},
                           {"unsloth/M-GGUF": detail([("M-Q4_K_M.gguf", 5 * GB)])}, tps_fn=lambda s, m: ms.est_tps(s, m, HW))
            return out["rows"]["mistralai/m-8b"]
        estimate = row()
        self.assertEqual(estimate["speed_basis"], "estimate")
        self.assertIn("estimate", estimate["text"])
        ms.state_update({"eff_bw": 200_000, "eff_mode": "cpu"})                 # what a speed test on this machine saves
        measured = row()
        self.assertEqual(measured["speed_basis"], "measured")
        self.assertIn("measured", measured["text"])
        self.assertGreater(measured["best"]["tps"], estimate["best"]["tps"], "the measurement wins over the table")

    def test_download_needs_a_published_sha256_for_every_part(self):
        def row(det):
            out = assemble({"source:unsloth": [copy_of("unsloth/M-GGUF", "mistralai/M-8B")]}, {"unsloth/M-GGUF": det})
            return out["rows"]["mistralai/m-8b"]
        whole = detail([("M-Q4_K_M.gguf", 5 * GB)])
        self.assertTrue(row(whole)["downloadable"])
        whole["siblings"][0]["lfs"] = None
        self.assertFalse(row(whole)["downloadable"], "no checksum, no download")
        split = detail([("M-Q4_K_M-00001-of-00002.gguf", 3 * GB), ("M-Q4_K_M-00002-of-00002.gguf", 3 * GB)])
        self.assertTrue(row(split)["downloadable"])
        split["siblings"][1]["lfs"] = {"sha256": "short"}
        self.assertFalse(row(split)["downloadable"], "one part without a checksum refuses the whole model")
        guessed = assemble({"source:unsloth": [copy_of("unsloth/M-GGUF", "mistralai/M-8B")]})
        self.assertFalse(guessed["rows"]["mistralai/m-8b"]["downloadable"], "a size guessed from the name is not downloadable")

    def test_a_repo_name_with_path_or_shell_characters_gets_no_download(self):               # B32
        for repo in ("evil/x;rm -rf ~-GGUF", "evil/a b-GGUF", "evil/..-GGUF", "$(x)/m-GGUF"):
            it = raw(repo, tags=["gguf"], gguf={"total": 8 * GB, "architecture": "llama"})
            row = next(iter(assemble({"source:x": [it]}, {repo: detail([("M-Q4_K_M.gguf", 5 * GB)])})["rows"].values()))
            self.assertEqual(row["label"], "ok", repo)
            self.assertFalse(row["downloadable"], repo)

    def test_the_size_of_a_model_with_no_file_list_is_guessed_and_says_so(self):
        out = assemble({"source:unsloth": [copy_of("unsloth/M-GGUF", "mistralai/M-8B")]})
        row = out["rows"]["mistralai/m-8b"]
        self.assertTrue(row["estimated"])
        self.assertEqual(row["label"], "ok")
        self.assertEqual(row["best"]["file"], "", "no file name is invented")
        nothing = raw("unsloth/Mystery-GGUF", tags=["gguf"])                       # no sizes, no parameter count anywhere
        row = next(iter(assemble({"source:unsloth": [nothing]})["rows"].values()))
        self.assertEqual(row["label"], "unknown")


class TestImplausibleHubTotal(Base):
    """Found 2026-12-19, live: Discover rated Qwen4-35B-A3B "Runs well: about 1020 tokens/s" on a 4-core CPU. The Hub's
    gguf.total for AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF is 26,817,024 (it counts the LoRA file in that repo), so the
    guessed Q4_K_M size was 16 MB. A total under a tenth of the size in the repo name is not the model's."""

    def test_a_total_far_below_the_name_is_replaced_by_the_name(self):
        self.assertEqual(hd.plausible_total_b(0.026817024, "Qwen4-35B-A3B-Uncensored-GGUF"), 35.0)
        self.assertEqual(hd.plausible_total_b(7.6, "Qwen3-8B-GGUF"), 7.6, "a near match keeps the Hub's exact count")
        self.assertEqual(hd.plausible_total_b(8.6, "Qwen3-Coder-30B-A3B-GGUF"), 8.6, "only a far lower count is replaced")
        self.assertEqual(hd.plausible_total_b(0.0, "Qwen3-8B-GGUF"), 8.0)
        self.assertEqual(hd.plausible_total_b(0.03, "Mystery-GGUF"), 0.03, "no size in the name: nothing to compare")

    def test_the_row_is_not_rated_as_running_well(self):
        cpu = ms.Hw(ram_mb=16384, cores=4)
        tiny = raw("AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF", tags=["gguf", "base_model:quantized:Qwen/Qwen4-35B-A3B"],
                   cardData={"base_model": "Qwen/Qwen4-35B-A3B"},
                   gguf={"architecture": "qwen4exp", "total": 26817024})
        with mock.patch.dict(os.environ, {"INCLUDE_ALL": "1"}):    # the real repo's name has "Uncensored" (EXCLUDE_RE)
            out = assemble({"source:x": [tiny]}, hw=cpu, tps_fn=lambda size, mode: ms.est_tps(size, mode, cpu))
        row = next(iter(out["rows"].values()))
        self.assertNotEqual(row["label"], "ok", row)
        self.assertGreater(row["best"]["size"], 15 * GB, row["best"])


class TestImplausibleHubTotalAmongCopies(Base):
    def test_a_copy_with_a_far_lower_count_than_the_other_copies_is_guessed_from_theirs(self):
        """Found 2026-12-19, live: DeepSeek-V4.1-Flash-1214 "Runs well: about 228 tokens/s", 67 MB, from
        AtomicChat/...-Uncensored-GSQ-RCO-GGUF (Hub gguf.total 114,925,568); unsloth's copy says 748,494,643,824.
        The name has no size, so only the other copies of the same model can tell."""
        cpu = ms.Hw(ram_mb=16384, cores=4)
        base = "deepseek-ai/DeepSeek-V4.1-Flash-1214"
        tags = ["gguf", f"base_model:quantized:{base}"]
        small = raw("AtomicChat/DeepSeek-V4.1-Flash-1214-Uncensored-GSQ-RCO-GGUF", tags=tags, cardData={"base_model": base},
                    gguf={"architecture": "deepseek41", "total": 114925568})
        real = raw("unsloth/DeepSeek-V4.1-Flash-1214-GGUF", tags=tags, cardData={"base_model": base},
                   gguf={"architecture": "deepseek41", "total": 748494643824})
        out = assemble({"source:x": [small, real]}, hw=cpu, tps_fn=lambda size, mode: ms.est_tps(size, mode, cpu))
        row = out["rows"][base.lower()]
        self.assertNotEqual(row["label"], "ok", row["best"])
        self.assertGreater(row["best"]["size"], 100 * GB)


class TestLicenceField(Base):
    """The licence name as the model card states it. Unknown stays unknown: never guessed, never taken from a
    neighbour, and never anything but a short plain id (it is shown on the page)."""

    def lic(self, **kw):
        return parsed(raw("a/B-8B", **kw))[0]["license"]

    def test_the_licence_is_read_from_the_card_then_from_the_licence_tag(self):
        self.assertEqual(self.lic(cardData={"license": "apache-2.0"}), "apache-2.0")
        self.assertEqual(self.lic(tags=["text-generation", "license:bsd-3-clause"]), "bsd-3-clause")
        self.assertEqual(self.lic(tags=["license:bsd-3-clause"], cardData={"license": "apache-2.0"}), "apache-2.0",
                         "the card is what the author wrote; the tag is only a copy of it")
        self.assertEqual(self.lic(cardData={"license": "other"}), "other", "a custom licence says so: read the card")
        self.assertEqual(self.lic(tags=["license:bsd-3-clause"], cardData={"license": ["a", "b"]}), "bsd-3-clause", "an unusable card value falls back to the tag")

    def test_anything_that_is_not_a_plain_licence_id_is_unknown(self):
        for bad in (None, 5, ["bsd-3-clause"], {"a": 1}, "", " ", "<img src=x onerror=1>", "a" * 60, "mit\nsecond", "two words"):
            with self.subTest(value=repr(bad)):
                self.assertEqual(self.lic(cardData={"license": bad}), "")
        self.assertEqual(self.lic(tags=["license:<b>"]), "")
        self.assertEqual(self.lic(), "", "no licence stated: nothing is shown, nothing is guessed")

    def test_a_row_shows_the_makers_licence_else_a_copys_else_nothing(self):
        base = "mistralai/M-8B"

        def quant(**card):
            return raw("unsloth/M-8B-GGUF", tags=["gguf", f"base_model:quantized:{base}"],
                       cardData=dict({"base_model": base}, **card), gguf={"architecture": "llama", "context_length": 8192, "total": 8 * GB})
        cases = (({"license": "apache-2.0"}, {"license": "bsd-3-clause"}, "apache-2.0"),     # the maker's word wins
                 ({}, {"license": "bsd-3-clause"}, "bsd-3-clause"),                                    # only the copy states one
                 ({}, {}, ""))                                                       # nobody does
        for original_card, copy_card, want in cases:
            with self.subTest(want=want):
                out = assemble({"maker:Mistral AI": [raw(base, cardData=original_card)], "source:unsloth": [quant(**copy_card)]})
                self.assertEqual(out["rows"][base.lower()]["license"], want)


class TestLists(Base):
    def test_top5_per_maker_is_newest_first_whatever_the_size(self):                           # B16
        dates = ["2026-01-05", "2026-12-01", "2026-03-09", "2026-11-11", "2026-07-07", "2026-12-05", "2026-02-02"]
        listing = [raw(f"mistralai/M-{i}-{70 if i == 1 else 7}B", createdAt=d + "T10:00:00.000Z") for i, d in enumerate(dates)]
        out = assemble({"maker:Mistral AI": listing})
        top = out["makers"]["Mistral AI"]["top"]
        self.assertEqual(top, ["mistralai/m-5-7b", "mistralai/m-1-70b", "mistralai/m-3-7b", "mistralai/m-4-7b",
                               "mistralai/m-2-7b"])
        self.assertEqual([out["rows"][k]["created"] for k in top],
                         ["2026-12-05", "2026-12-01", "2026-11-11", "2026-07-07", "2026-03-09"])
        self.assertEqual(len(top), 5)
        self.assertEqual(out["makers"]["Mistral AI"]["found"], 7)

    def test_only_text_generation_models_are_counted(self):                                      # B17
        data = fixture("barometer_listing_mistralai.json")["models"]
        out = assemble({"maker:Mistral AI": data})
        self.assertEqual(sorted(out["rows"]), ["mistralai/ministral-3-8b-instruct", "mistralai/mistral-small-4-24b-instruct"])
        self.assertEqual(out["overview"]["new"], 2)
        no_tag = assemble({"maker:Mistral AI": [raw("mistralai/Img", pipeline_tag="text-to-image"),
                                                raw("mistralai/Speech", pipeline_tag="automatic-speech-recognition"),
                                                raw("mistralai/Vision-8B", pipeline_tag="image-text-to-text"),
                                                raw("mistralai/Plain-8B", pipeline_tag=None)]})
        self.assertEqual(sorted(no_tag["rows"]), ["mistralai/plain-8b", "mistralai/vision-8b"])
        embed = raw("x/E-GGUF", tags=["gguf"], gguf={"architecture": "bert", "total": 10 ** 8})
        self.assertEqual(assemble({"source:unsloth": [embed]})["rows"], {}, "an embedding model is not a chat model")

    def test_a_maker_with_nothing_new_says_where_it_looked(self):                              # B18
        out = assemble({"maker:Amazon": []})
        info = out["makers"]["Amazon"]
        self.assertEqual((info["found"], info["top"]), (0, []))
        self.assertIn("amazon", info["looked"][0].lower())
        self.assertIn("nothing", info["note"].lower())
        silent = assemble({})
        self.assertIn("did not look", silent["makers"]["Amazon"]["note"].lower())

    def test_source_tabs_list_trending_for_unsloth_lmstudio_and_ggml(self):                      # B19
        calls = []
        result = b.refresh(HW, fetch=self.hub(calls), now=1000.0)
        self.assertEqual(result["state"], "done")
        for src in b.SOURCES:
            urls = [u for u in calls if f"author={src}&" in u]
            self.assertEqual(len(urls), 1, src)
            self.assertIn("sort=trendingScore&direction=-1", urls[0])
            self.assertIn("filter=gguf", urls[0])
        snap = b.load()
        self.assertEqual(snap["lists"]["source:unsloth"],
                         ["mistralai/ministral-3-8b-instruct", "mistralai/mistral-small-4-24b-instruct", "qwen/qwen3.5-35b-a3b"])
        self.assertEqual(snap["lists"]["source:ggml-org"], ["mistralai/ministral-3-8b-instruct"])

    def test_a_cut_down_file_is_labelled_tight_and_never_runs_well(self):
        copies = [copy_of("unsloth/Cut-GGUF", "mistralai/Cut-8B"), copy_of("unsloth/A-GGUF", "mistralai/A-8B"),
                  copy_of("unsloth/S-GGUF", "mistralai/S-24B")]
        out = assemble({"source:unsloth": copies},
                       {"unsloth/Cut-GGUF": detail([("C-IQ2_XXS.gguf", 3 * GB)]),
                        "unsloth/A-GGUF": detail([("A-Q4_K_M.gguf", 5 * GB)]),
                        "unsloth/S-GGUF": detail([("S-Q4_K_M.gguf", 14 * GB)], total=24 * GB)})
        row = out["rows"]["mistralai/cut-8b"]
        self.assertEqual(row["label"], "tight")
        self.assertNotIn("Runs well", row["text"])
        self.assertRegex(row["text"], r"^Tight fit: about \d+ tokens/s")
        self.assertIn("4 bits", row["text"])
        self.assertTrue(row["downloadable"])
        keys = [r["key"] for r in b.select(out, view="runs")]
        self.assertEqual(keys, ["mistralai/a-8b", "mistralai/cut-8b", "mistralai/s-24b"])
        self.assertLess(b._LABEL_ORDER["ok"], b._LABEL_ORDER["tight"])
        self.assertLess(b._LABEL_ORDER["tight"], b._LABEL_ORDER["slow"])

    def test_a_file_that_nearly_fills_memory_is_labelled_tight_with_its_reason(self):
        limit_mb = HW.ram_mb * 60 // 100 * 95 // 100
        out = assemble({"source:unsloth": [copy_of("unsloth/Full-GGUF", "mistralai/Full-8B")]},
                       {"unsloth/Full-GGUF": detail([("F-Q4_K_M.gguf", (limit_mb - 500) * 1048576)])},
                       tps_fn=lambda size, mode: 20)
        row = out["rows"]["mistralai/full-8b"]
        self.assertEqual(row["label"], "tight", row)
        self.assertIn("close other programs", row["text"])
        self.assertNotIn("2 bits", row["text"])

    def test_a_copy_that_is_not_cut_down_is_preferred(self):
        base = "mistralai/M-8B"
        out = assemble({"source:a": [copy_of("unsloth/M-GGUF", base)], "source:b": [copy_of("randomuser/M-GGUF", base)]},
                       {"unsloth/M-GGUF": detail([("M-IQ2_M.gguf", 3 * GB)]),
                        "randomuser/M-GGUF": detail([("M-Q4_K_M.gguf", 5 * GB)])})
        row = out["rows"][base.lower()]
        self.assertEqual((row["label"], row["best"]["repo"]), ("tight", "unsloth/M-GGUF"), "a rating never beats trust")
        out = assemble({"source:a": [copy_of("unsloth/M-GGUF", base)], "source:b": [copy_of("ggml-org/M-GGUF", base)]},
                       {"unsloth/M-GGUF": detail([("M-IQ2_M.gguf", 3 * GB)]),
                        "ggml-org/M-GGUF": detail([("M-Q4_K_M.gguf", 5 * GB)])})
        row = out["rows"][base.lower()]
        self.assertEqual((row["label"], row["best"]["repo"]), ("ok", "ggml-org/M-GGUF"), "between trusted copies it does")

    def test_overview_counts_add_up(self):                                                       # B20
        data = [raw(f"amazon/N-{i}-B", createdAt=f"2026-12-0{i}T00:00:00Z") for i in range(1, 4)]
        copies = [copy_of("unsloth/A-GGUF", "mistralai/A-8B"), copy_of("unsloth/B-GGUF", "mistralai/B-24B"),
                  copy_of("unsloth/C-GGUF", "mistralai/C-70B")]
        out = assemble({"maker:Amazon": data, "maker:Mistral AI": copies},
                       {"unsloth/A-GGUF": detail([("A-Q4_K_M.gguf", 5 * GB)]),
                        "unsloth/B-GGUF": detail([("B-Q4_K_M.gguf", 14 * GB)], total=24 * GB),
                        "unsloth/C-GGUF": detail([("C-Q4_K_M.gguf", 42 * GB)], total=70 * GB)})
        ov = out["overview"]
        self.assertEqual(ov["new"], 6)
        self.assertEqual((ov["ok"], ov["slow"], ov["big"], ov["nogguf"]), (1, 1, 1, 3))
        self.assertEqual(ov["new"], sum(ov["by_label"].values()))
        self.assertEqual(ov["europe"], 3, "the three Mistral AI rows")

    def hub(self, calls, down=(), listing=None):
        """A fake Hugging Face: serves the fixtures by URL, answers anything else with an empty list."""
        def fetch(url):
            calls.append(url)
            if any(d in url for d in down):
                return None
            if listing:
                got = listing(url)
                if got is not None:
                    return got
            for author, name in (("mistralai", "mistralai"), ("unsloth", "unsloth"),
                                 ("lmstudio-community", "lmstudio"), ("ggml-org", "ggml")):
                if f"author={author}&" in url:
                    return fixture(f"barometer_listing_{name}.json")["models"]
            if "?blobs=true" in url:
                return fixture("barometer_detail_ministral.json") if "Ministral" in url else None
            return []
        return fetch


class TestMovers(unittest.TestCase):
    def snap(self, lists, hw="a"):
        rows = {k: {"name": k} for keys in lists.values() for k in keys}
        return {"hw": hw, "lists": lists, "rows": rows}

    def test_movers_compare_with_the_previous_refresh(self):                                    # B21
        prev = self.snap({"source:unsloth": ["a", "b", "c", "d"]})
        cur = self.snap({"source:unsloth": ["b", "a", "e", "c"]})
        m = b.movers(prev, cur)
        self.assertTrue(m["available"])
        moved = {x["key"]: (x["from"], x["to"]) for x in m["up"] + m["down"]}
        self.assertEqual(moved, {"a": (1, 2), "b": (2, 1), "c": (3, 4)})
        self.assertEqual([x["key"] for x in m["new"]], ["e"])
        self.assertEqual([x["key"] for x in m["gone"]], ["d"])

    def test_first_refresh_has_no_movers_and_says_so(self):                                      # B22
        m = b.movers(None, self.snap({"source:unsloth": ["a"]}))
        self.assertFalse(m["available"])
        self.assertIn("first", m["reason"].lower())
        self.assertEqual((m["up"], m["down"], m["new"], m["gone"]), ([], [], [], []))

    def test_movers_are_not_computed_across_different_hardware(self):                         # B23
        m = b.movers(self.snap({"source:unsloth": ["a"]}, hw="16-0"), self.snap({"source:unsloth": ["a", "b"]}, hw="32-8"))
        self.assertFalse(m["available"])
        self.assertIn("hardware", m["reason"].lower())
        self.assertEqual(m["new"], [])

    def test_the_same_machine_read_a_few_mb_differently_is_still_compared(self):
        """The OS reports RAM a few MB differently from one run to the next; that is the same machine."""
        a = Hw(ram_mb=32768, cores=8, gpu_kind="none").sig()
        c = Hw(ram_mb=32761, cores=8, gpu_kind="none").sig()
        self.assertNotEqual(a, c)
        m = b.movers(self.snap({"source:unsloth": ["a"]}, hw=a), self.snap({"source:unsloth": ["a", "b"]}, hw=c))
        self.assertTrue(m["available"], m["reason"])
        self.assertEqual([x["key"] for x in m["new"]], ["b"])


class TestFacts(Base):
    """What the page filters on: family, good for, mixture of experts and popularity, read from whole words of the
    model's name (never from part of a word: 'phi' is not in 'dolphin', 'story' is not in 'history')."""

    def test_family_is_read_from_whole_words(self):
        cases = {
            "Qwen/Qwen3.5-35B-A3B": ["qwen"], "Qwen/QwQ-32B": ["qwen"], "meta-llama/Llama-3.1-8B-Instruct": ["llama"],
            "codellama/CodeLlama-7b-hf": ["llama"], "deepseek-ai/DeepSeek-R1-Distill-Qwen-7B": ["qwen", "deepseek"],
            "google/gemma-3-4b-it": ["gemma"], "google/codegemma-7b": ["gemma"], "mistralai/Ministral-3-8B-Instruct": ["mistral"],
            "mistralai/Devstral-Small-2505": ["mistral"], "mistralai/Mixtral-8x7B-Instruct-v0.1": ["mistral"],
            "microsoft/Phi-4-mini-instruct": ["phi"], "microsoft/phi4": ["phi"],
            "cognitivecomputations/dolphin-2.9-mixtral": ["mistral"],            # not Phi: 'phi' is inside 'dolphin'
            "x/Dolphin3.0-R1": [], "ibm-granite/granite-4.0-h-small": [], "x/Ollama-helper-7B": [],
        }
        for name, want in cases.items():
            self.assertEqual(b.families(name), want, name)

    def test_good_for_is_read_from_whole_words_and_chat_is_the_default(self):
        cases = {
            "Qwen/Qwen2.5-Coder-7B-Instruct": ["coding", "chat"], "bigcode/starcoder2-15b": ["coding"],
            "mistralai/Devstral-Small-2505": ["coding"], "x/DeepCoder-14B": ["coding"],
            "deepseek-ai/DeepSeek-R1-Distill-Qwen-7B": ["reasoning"], "Qwen/QwQ-32B": ["reasoning"],
            "Qwen/Qwen3-4B-Thinking-2507": ["reasoning"], "Qwen/Qwen2.5-Math-7B": ["reasoning"],
            "x/Agent-Tools-8B": ["agentic"], "x/Llama-3-8B-Function-Calling": ["agentic"],
            "x/Story-Writer-12B": ["creative"], "x/Mistral-RP-7B": ["creative"],
            "google/gemma-3-4b-it": ["chat"], "Qwen/Qwen3-8B": ["chat"],
            "Qwen/Qwen3-8B-Base": [],                         # a base model is not tuned to chat
            "x/History-Encoder-Transaction-7B": ["chat"],     # history, encoder, transaction: no story, code or action
            "x/Llama-3-8B-abliterated": ["chat"], "x/Qwen3-8B-uncensored": ["chat"],     # not 'creative'
        }
        for name, want in cases.items():
            self.assertEqual(b.good_for(name), want, name)

    def test_mixture_of_experts_from_the_name_the_type_or_the_engine(self):
        self.assertTrue(b.is_moe("Qwen/Qwen3.5-35B-A3B", "", False))
        self.assertTrue(b.is_moe("mistralai/Mixtral-8x7B-v0.1", "", False))
        self.assertTrue(b.is_moe("x/Thing-20B", "qwen3moe", False))
        self.assertTrue(b.is_moe("openai/gpt-oss-20b", "gpt-oss", False))
        self.assertTrue(b.is_moe("x/Thing", "", True), "hf_discover found active parameters")
        for name, arch in (("Qwen/Qwen3-8B", "qwen3"), ("x/Max-7B", ""), ("x/Box-7B", "llama")):
            self.assertFalse(b.is_moe(name, arch, False), name)

    def test_rows_carry_the_facts_and_one_popularity(self):
        out = assemble({"source:unsloth": [copy_of("unsloth/Q-GGUF", "Qwen/Qwen2.5-Coder-7B-Instruct", downloads=300, likes=2)],
                        "maker:Qwen": [raw("Qwen/Qwen2.5-Coder-7B-Instruct", downloads=700, likes=3)]})
        row = out["rows"]["qwen/qwen2.5-coder-7b-instruct"]
        self.assertEqual((row["families"], row["good_for"], row["moe"]), (["qwen"], ["coding", "chat"], False))
        self.assertEqual(row["popularity"], hd.popularity({"downloads": 1000, "likes": 5}))


class TestSelect(unittest.TestCase):
    """barometer.select: the views, filters and sorts the page and `launchpad radar` share, on the page's snapshot."""
    @classmethod
    def setUpClass(cls):
        import barometer_fixture
        cls.snap = barometer_fixture.snapshot()

    def keys(self, **kw):
        return [r["key"] for r in b.select(self.snap, **kw)]

    CODER, R1 = "qwen/qwen3-coder-30b-a3b-instruct", "deepseek-ai/deepseek-r1-distill-qwen-7b"
    G12, E2B, MIN, SMALL = ("google/gemma-4-12b-it", "google/gemma-4-e2b-it", "mistralai/ministral-3-8b-instruct",
                            "mistralai/mistral-small-4-24b-instruct")

    def test_runs_here_is_what_runs_well_newest_first_then_what_runs_slowly(self):
        # Same date (ministral, e2b): the more popular first. Too big, licence first and no GGUF are not in it.
        self.assertEqual(self.keys(view="runs"), [self.G12, self.CODER, self.MIN, self.E2B, self.R1, self.SMALL])

    def test_the_other_views(self):
        # The whole Hub's trending list first, then each quantizer's, each model once.
        lists = self.snap["lists"]
        quantizers = [k for s in b.SOURCES for k in lists.get(f"source:{s}", [])]
        want = [self.CODER, self.R1, self.MIN] + [k for i, k in enumerate(quantizers) if k not in quantizers[:i]
                                                  and k not in (self.CODER, self.R1, self.MIN)]
        self.assertEqual(self.keys(view="trending"), want)
        self.assertGreater(len(want), 3, "the quantizers add models of their own")
        self.assertEqual(self.keys(view="europe"), [self.SMALL, self.MIN])
        makers = self.keys(view="makers")
        self.assertEqual(len(makers), len(set(makers)))
        self.assertEqual(set(makers), {k for lid, ks in self.snap["lists"].items() if lid.startswith("maker:") for k in ks})
        with self.assertRaises(ValueError):
            b.select(self.snap, view="nope")

    def test_filters(self):
        self.assertEqual(self.keys(view="runs", family="qwen"), [self.CODER, self.R1])
        self.assertEqual(self.keys(view="runs", family="deepseek"), [self.R1])
        self.assertEqual(self.keys(view="runs", good_for="coding"), [self.CODER])
        self.assertEqual(self.keys(view="runs", good_for="reasoning"), [self.R1])
        self.assertEqual(self.keys(view="runs", moe=True), [self.CODER])
        self.assertEqual(self.keys(view="runs", family="phi"), [])
        self.assertEqual(self.keys(view="runs", gpu_only=True), [], "nothing runs on a graphics card on this machine")

    def test_search_reads_name_maker_quantization_and_sources_and_needs_every_word(self):
        self.assertEqual(self.keys(view="runs", search="MISTRAL"), [self.MIN, self.SMALL])
        self.assertEqual(self.keys(view="runs", search="q8_0"), [self.E2B])
        self.assertEqual(self.keys(view="runs", search="bartowski"), [self.CODER])
        self.assertEqual(self.keys(view="runs", search="ministral instruct"), [self.MIN])
        self.assertEqual(self.keys(view="runs", search="ministral coder"), [])
        self.assertEqual(self.keys(view="runs", search="  "), self.keys(view="runs"))

    def test_sorts_keep_the_view_order_for_ties(self):
        self.assertEqual(self.keys(view="runs", sort="popular"), [self.CODER, self.MIN, self.G12, self.SMALL, self.R1, self.E2B])
        self.assertEqual(self.keys(view="runs", sort="fastest"), [self.E2B, self.CODER, self.G12, self.MIN, self.R1, self.SMALL])
        self.assertEqual(self.keys(view="runs", sort="smallest"), [self.E2B, self.G12, self.CODER, self.MIN, self.R1, self.SMALL])
        newest = self.keys(view="trending", sort="newest")
        dates = [self.snap["rows"][k]["created"] for k in newest]
        self.assertEqual(dates, sorted(dates, reverse=True))
        names = [r["name"].lower() for r in b.select(self.snap, view="runs", sort="name")]
        self.assertEqual(names, sorted(names))
        with self.assertRaises(ValueError):
            b.select(self.snap, sort="nope")

    def test_rows_without_a_file_sort_last_for_speed_and_size(self):
        got = self.keys(view="makers", sort="fastest")
        no_file = [k for k in got if not self.snap["rows"][k].get("best")]
        self.assertTrue(no_file)
        self.assertEqual(got[-len(no_file):], no_file)

    def test_the_page_gets_the_facts_even_from_an_old_snapshot(self):
        old = json.loads(json.dumps(self.snap))
        for row in old["rows"].values():
            for k in ("families", "good_for", "moe", "popularity"):
                row.pop(k, None)
        with mock.patch.object(b, "load", return_value=old):
            rows = b.view(now=self.snap["updated_ts"])["snapshot"]["rows"]
        self.assertEqual({k: (r["families"], r["good_for"], r["moe"], r["popularity"]) for k, r in rows.items()},
                         {k: (r["families"], r["good_for"], r["moe"], r["popularity"]) for k, r in self.snap["rows"].items()})

    def test_an_old_snapshot_without_the_facts_is_read_from_the_name(self):
        old = json.loads(json.dumps(self.snap))
        for row in old["rows"].values():
            for k in ("families", "good_for", "moe", "popularity"):
                row.pop(k, None)
        self.assertEqual([r["key"] for r in b.select(old, view="runs", family="qwen")], [self.CODER, self.R1])
        self.assertEqual([r["key"] for r in b.select(old, view="trending", good_for="coding")], [self.CODER])


class TestRefresh(Base):
    hub = TestLists.hub

    def test_one_trending_list_of_all_gguf_on_the_hub(self):
        calls = []
        b.refresh(HW, fetch=self.hub(calls, listing=lambda u: fixture("barometer_listing_unsloth.json")["models"]
                                     if "author=" not in u and "?blobs" not in u else None), now=1000.0)
        trending = [u for u in calls if "author=" not in u and "?blobs" not in u]
        self.assertEqual(len(trending), 1, calls)
        self.assertIn("filter=gguf&sort=trendingScore&direction=-1", trending[0])
        snap = b.load()
        self.assertTrue(snap["lists"]["trending"], "rows from the whole Hub")
        self.assertTrue(snap["status"]["lists"]["trending"]["ok"])

    def test_opening_the_page_makes_no_network_request(self):                                   # B24
        def boom(*a, **k):
            raise AssertionError("the network was touched")
        with mock.patch.object(hub, "http_json", boom), mock.patch.object(hub, "http_get", boom), \
                mock.patch("hub.http_json", boom):
            self.assertIsNone(b.load())
            view = b.view()
            self.assertIsNone(view["snapshot"])
            self.assertEqual(view["refresh"]["state"], "idle")
            self.assertEqual(view["extra_accounts"], [])

    def test_refresh_stays_within_its_request_budget(self):                                     # B25
        calls = []

        def listing(url):
            if "author=" in url and "filter=gguf" not in url:                   # every maker has 12 models, all without GGUF
                author = url.split("author=")[1].split("&")[0]
                return [raw(f"{author}/M-{i}-8B", createdAt=f"2026-11-{i + 10:02d}T00:00:00Z") for i in range(12)]
            if "filter=gguf" in url:                                            # and every source lists 50 copies
                return [copy_of(f"x/C{i}-GGUF", f"someone/C{i}-8B") for i in range(50)]
            return None
        result = b.refresh(HW, fetch=self.hub(calls, listing=listing), now=1000.0)
        self.assertEqual(result["state"], "done")
        self.assertLessEqual(len(calls), b.REQUEST_BUDGET)
        self.assertEqual(len(calls), b.REQUEST_BUDGET, "the spare requests go on checking real file sizes")
        snap = b.load()
        self.assertEqual(snap["status"]["requests"], len(calls))
        self.assertGreater(snap["status"]["details_wanted"], snap["status"]["details_fetched"])
        small = []
        b.refresh(HW, fetch=self.hub(small, listing=listing), budget=5, now=1001.0)
        self.assertEqual(len(small), 5)
        skipped = [k for k, v in b.load()["status"]["lists"].items() if v.get("why") == "request budget used up"]
        self.assertTrue(skipped, "what was not asked for is said, not hidden")

    def test_two_clicks_start_one_refresh(self):                                                # B26
        started, release, calls = threading.Event(), threading.Event(), []

        def slow_fetch(url):
            calls.append(url)
            started.set()
            release.wait(10)
            return []
        first = {}
        t = threading.Thread(target=lambda: first.update(b.refresh(HW, fetch=slow_fetch, now=1.0)))
        t.start()
        self.assertTrue(started.wait(10))
        self.assertEqual(b.status()["state"], "running")
        n = len(calls)
        self.assertEqual(b.refresh(HW, fetch=slow_fetch, now=2.0)["state"], "busy")
        self.assertEqual(len(calls), n, "the second click fetched nothing")
        release.set()
        t.join(10)
        self.assertEqual(first["state"], "done")
        self.assertEqual(b.status()["state"], "idle")

    def test_offline_refresh_keeps_the_last_snapshot_and_says_how_old(self):                   # B27
        b.refresh(HW, fetch=self.hub([]), now=1000.0)
        before = (self.tmp / "radar" / "barometer" / "latest.json").read_bytes()
        out = b.refresh(HW, fetch=lambda url: None, now=1000.0 + 7200)
        self.assertEqual((out["state"], out["kept"]), ("offline", True))
        self.assertEqual((self.tmp / "radar" / "barometer" / "latest.json").read_bytes(), before)
        view = b.view(now=1000.0 + 7200)
        self.assertEqual(view["age_s"], 7200)
        self.assertEqual(view["refresh"]["state"], "offline")
        self.assertIn("2 hours", view["refresh"]["message"])
        self.assertEqual(b.refresh(HW, fetch=lambda url: None, now=5.0)["state"], "offline")
        fresh = b.view(now=1000.0 + 7200)
        self.assertIsNotNone(fresh["snapshot"], "still the old snapshot")

    def test_offline_with_no_snapshot_says_nothing_was_saved(self):
        out = b.refresh(HW, fetch=lambda url: None, now=1.0)
        self.assertEqual((out["state"], out["kept"]), ("offline", False))
        self.assertIsNone(b.view()["snapshot"])
        self.assertIn("no saved", b.view()["refresh"]["message"].lower())

    def test_a_proxy_that_refuses_the_connection_is_named_in_the_offline_message_not_called_gated(self):
        """The refresh asks through hub.http_json (no fake fetch), so the reason of the failed request is the Hub's own."""
        refused = urllib.error.URLError(OSError("Tunnel connection failed: 403 Forbidden"))
        reason = "network, firewall or proxy: Tunnel connection failed: 403 Forbidden"
        with mock.patch.object(hub, "http_get", side_effect=refused):
            nothing = b.refresh(HW, now=1.0)
        self.assertEqual((nothing["state"], nothing["kept"]), ("offline", False))
        self.assertIn(reason, nothing["message"])
        self.assertIn("no saved snapshot yet", nothing["message"].lower())
        self.assertNotIn("gated", nothing["message"])
        b.refresh(HW, fetch=self.hub([]), now=1000.0)
        with mock.patch.object(hub, "http_get", side_effect=refused):
            kept = b.refresh(HW, now=1000.0 + 7200)
        self.assertEqual((kept["state"], kept["kept"]), ("offline", True))
        self.assertIn(reason, kept["message"])
        self.assertIn("Showing the snapshot from 2 hours ago.", kept["message"])
        self.assertEqual(b.view(now=1000.0 + 7200)["refresh"]["message"], kept["message"], "the page reads the same words")

    def test_the_offline_message_does_not_borrow_an_old_failure_when_the_fetch_is_not_the_hubs(self):
        """last_failure() is the Hub's record of its own calls; a fetch the caller supplied never wrote to it."""
        refused = urllib.error.URLError(OSError("Tunnel connection failed: 403 Forbidden"))
        with mock.patch.object(hub, "http_get", side_effect=refused):
            hub.http_json(f"{hub.HF_API}/models?limit=1")               # leaves a failure on record on this thread
        out = b.refresh(HW, fetch=lambda url: None, now=1.0)
        self.assertNotIn("Tunnel connection failed", out["message"])
        self.assertTrue(out["message"].startswith("No answer from Hugging Face"))

    def test_partial_failure_shows_what_worked_and_what_did_not(self):                         # B28
        b.refresh(HW, fetch=self.hub([]), now=1000.0)
        first = b.load()
        out = b.refresh(HW, fetch=self.hub([], down=("author=mistralai&", "author=ggml-org&")), now=2000.0)
        self.assertEqual(out["state"], "done")
        lists = b.load()["status"]["lists"]
        self.assertFalse(lists["maker:Mistral AI"]["ok"])
        self.assertFalse(lists["source:ggml-org"]["ok"])
        self.assertTrue(lists["source:unsloth"]["ok"])
        self.assertTrue(lists["maker:Google"]["ok"])
        snap = b.load()
        self.assertEqual(snap["lists"]["maker:Mistral AI"], first["lists"]["maker:Mistral AI"], "the old list is kept")
        self.assertTrue(lists["maker:Mistral AI"]["stale"] and lists["source:ggml-org"]["stale"])
        self.assertNotIn("stale", lists["source:unsloth"])
        self.assertEqual(snap["updated_at"], b.iso(2000.0))

    def test_snapshot_is_written_atomically_inside_its_folder(self):                          # B29
        done = []
        real = os.replace
        with mock.patch("barometer.os.replace", side_effect=lambda s, d: (done.append((Path(s), Path(d))), real(s, d))[1]):
            b.refresh(HW, fetch=self.hub([]), now=1000.0)
        folder = self.tmp / "radar" / "barometer"
        writes = [(s, d) for s, d in done if d.parent == folder]          # the state file is written too (hardware note)
        self.assertEqual([d for _, d in writes], [folder / "latest.json"])
        self.assertNotEqual(writes[0][0], writes[0][1], "written beside the file, then renamed over it")
        self.assertEqual(writes[0][0].parent, folder)
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["latest.json"], "no temporary file is left")
        self.assertEqual([p.name for p in (self.tmp / "radar").iterdir()], ["barometer"])
        good = (folder / "latest.json").read_bytes()
        with mock.patch("barometer.os.replace", side_effect=OSError("disk full")):
            out = b.refresh(HW, fetch=self.hub([]), now=2000.0)
        self.assertEqual(out["state"], "error")
        self.assertEqual((folder / "latest.json").read_bytes(), good, "a failed write leaves the old snapshot whole")
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["latest.json"])

    def test_a_corrupt_or_old_format_snapshot_is_ignored_not_fatal(self):                      # B30
        folder = self.tmp / "radar" / "barometer"
        folder.mkdir(parents=True)
        for text in ("{not json", "[]", "null", '{"format": 0, "rows": {}, "lists": {}, "updated_at": "x"}',
                     '{"format": %d, "rows": [], "lists": {}, "updated_at": "x"}' % b.FORMAT,
                     '{"format": %d, "rows": {}, "lists": {}}' % b.FORMAT, "\x00\xff"):
            (folder / "latest.json").write_text(text, encoding="utf-8")
            self.assertIsNone(b.load(), text)
            self.assertIsNone(b.view()["snapshot"])
        self.assertEqual(b.refresh(HW, fetch=self.hub([]), now=1.0)["state"], "done", "a refresh heals it")
        self.assertIsNotNone(b.load())

    def test_a_refresh_that_crashes_reports_an_error_and_unlocks(self):
        def broken(url):
            raise RuntimeError("boom")
        out = b.refresh(HW, fetch=broken, now=1.0)
        self.assertEqual(out["state"], "error")
        self.assertEqual(b.status()["state"], "error")
        self.assertEqual(b.refresh(HW, fetch=self.hub([]), now=2.0)["state"], "done")

    def test_the_second_refresh_has_movers_on_the_same_machine_and_none_on_another(self):
        b.refresh(HW, fetch=self.hub([]), now=1000.0)
        self.assertFalse(b.load()["movers"]["available"])
        b.refresh(HW, fetch=self.hub([]), now=2000.0)
        self.assertTrue(b.load()["movers"]["available"])
        other = Hw(ram_mb=8192, cores=4, gpu_kind="none")
        b.refresh(other, fetch=self.hub([]), now=3000.0)
        self.assertFalse(b.load()["movers"]["available"])
        self.assertIn("hardware", b.load()["movers"]["reason"].lower())

    def test_details_are_fetched_for_the_rows_shown_and_give_real_sizes(self):
        calls = []
        b.refresh(HW, fetch=self.hub(calls), now=1000.0)
        self.assertTrue([u for u in calls if "?blobs=true" in u and "Ministral-3-8B" in u])
        row = b.load()["rows"]["mistralai/ministral-3-8b-instruct"]
        self.assertFalse(row["estimated"])
        self.assertTrue(row["downloadable"], "both files carry a published sha256 in the fixture")
        self.assertEqual(row["best"]["quant"], "Q8_0" if row["best"]["size"] > 8 * GB else "Q4_K_M")
        small = b.load()["rows"]["mistralai/mistral-small-4-24b-instruct"]
        self.assertTrue(small["estimated"], "the detail answer was missing: the size stays an estimate")
        self.assertFalse(small["downloadable"])

    def test_added_makers_are_looked_up_too(self):
        b.add_account("acme-labs")
        calls = []
        b.refresh(HW, fetch=self.hub(calls), now=1000.0)
        self.assertEqual(len([u for u in calls if "author=acme-labs&" in u]), 1)
        self.assertIn("maker:acme-labs", b.load()["lists"])

    def test_wrong_types_in_hub_json_are_skipped_with_a_reason(self):                          # B31
        data = [raw("ok/Fine-8B"), "a string", 7, None, {"no": "id"}, {"id": 5}, {"id": ""},
                raw("x/Odd-8B", downloads="lots", likes=None, tags={"a": 1}, siblings=None, cardData=["x"], createdAt=12),
                raw("x/Gated-8B", gated="manual", trendingScore="high", pipeline_tag=["a"])]
        items, notes = b.parse_listing(data)
        self.assertEqual([i["id"] for i in items], ["ok/Fine-8B", "x/Odd-8B", "x/Gated-8B"])
        odd = items[1]
        self.assertEqual((odd["downloads"], odd["likes"], odd["tags"], odd["siblings"], odd["created"]), (0, 0, [], [], ""))
        self.assertTrue(items[2]["gated"])
        self.assertGreaterEqual(len(notes), 5)
        self.assertTrue(all(isinstance(n, str) and n for n in notes))
        self.assertTrue(any("x/Odd-8B" in n and "downloads" in n for n in notes))
        self.assertEqual(b.parse_listing({"error": "rate limited"}), ([], ["the Hub did not answer with a list"]))
        self.assertEqual(b.parse_listing(None)[0], [])
        sib = b.parse_listing([raw("x/S-GGUF", siblings=[{"rfilename": "a.gguf", "size": "9"}, "junk", {"size": 1}, None,
                                                         {"rfilename": 4}])])[0][0]
        self.assertEqual(sib["siblings"], [{"rfilename": "a.gguf", "size": 0}])

    def test_infinity_and_nan_in_hub_json_are_skipped_not_fatal(self):
        """json.loads takes Infinity, NaN and 1e999; int() of them raises. One such number must not end the refresh."""
        data = json.loads('[{"id": "x/Inf-8B", "downloads": Infinity, "likes": 1e999, "gguf": {"total": NaN}}]')
        items, notes = b.parse_listing(data)
        self.assertEqual((items[0]["downloads"], items[0]["likes"]), (0, 0))
        self.assertTrue(any("x/Inf-8B" in n and "downloads" in n for n in notes))
        self.assertEqual(b.parse_listing([raw("x/G-GGUF", gguf="nope", cardData={"base_model": {"a": 1}})])[0][0]["base"], [])

    def test_wrong_types_in_a_detail_answer_do_not_crash_a_refresh(self):
        calls = []
        junk = {"gated": None, "gguf": [], "siblings": [None, "x", {"rfilename": 3}, {"rfilename": "M.gguf", "size": "big",
                                                                                      "lfs": "nope"}]}
        out = b.refresh(HW, fetch=self.hub(calls, listing=lambda u: junk if "?blobs=true" in u else None), now=1.0)
        self.assertEqual(out["state"], "done")
        self.assertFalse(b.load()["rows"]["mistralai/ministral-3-8b-instruct"]["downloadable"])

    def test_huge_listings_are_capped(self):                                                    # B33
        data = [raw(f"x/M-{i}-GGUF", tags=["gguf"]) for i in range(5000)]
        items, notes = b.parse_listing(data, cap=100)
        self.assertEqual(len(items), 100)
        self.assertTrue(any("100" in n for n in notes))
        calls = []

        def listing(url):
            if "author=" in url:
                return [raw(f"x/M-{i}-8B", createdAt=f"2026-11-{i % 28 + 1:02d}T00:00:00Z") for i in range(5000)]
            return None
        b.refresh(HW, fetch=self.hub(calls, listing=listing), now=1.0)
        snap = b.load()
        self.assertLessEqual(len(snap["rows"]), 400)
        self.assertLessEqual(max(len(v) for v in snap["lists"].values()), max(b.TOP_N, b.TAB_N))
        self.assertLessEqual(len((self.tmp / "radar" / "barometer" / "latest.json").read_bytes()), 4_000_000)

    def test_urls_ask_for_the_right_listing(self):
        maker = b.listing_url("Qwen", gguf=False, sort="createdAt", limit=30)
        self.assertIn("/models?author=Qwen&sort=createdAt&direction=-1&limit=30", maker)
        # No pipeline_tag on the Hub query: asking for text-generation alone would leave out image-text-to-text, which
        # the rows keep. Non-text models are dropped locally (test_only_text_generation_models_are_counted).
        for url in (maker, b.listing_url("unsloth", gguf=True, sort="trendingScore", limit=40)):
            self.assertNotIn("pipeline_tag=", url)
        self.assertNotIn("filter=gguf", maker)
        self.assertEqual(maker.count("expand[]="), len(b.EXPAND))
        self.assertIn("filter=gguf", b.listing_url("unsloth", gguf=True, sort="trendingScore", limit=40))
        self.assertTrue(b.listing_url("a b", gguf=False, sort="createdAt", limit=1).count("a%20b"))
        self.assertTrue(b.listing_url("x", gguf=True, sort="createdAt", limit=1).startswith(ms.HF_API))
        self.assertTrue(b.detail_url("unsloth/A-GGUF").endswith("/models/unsloth/A-GGUF?blobs=true"))

    def test_view_says_how_old_the_snapshot_is(self):
        b.refresh(HW, fetch=self.hub([]), now=1000.0)
        view = b.view(now=1000.0 + 90)
        self.assertEqual(view["age_s"], 90)
        self.assertEqual(view["snapshot"]["hw"], HW.sig())
        self.assertEqual([m["name"] for m in view["makers"]][:2], ["Google", "Meta"])
        self.assertEqual(b.age_text(None), "never")
        self.assertEqual([b.age_text(s) for s in (5, 600, 7200, 3 * 86400)], ["just now", "10 minutes", "2 hours", "3 days"])
        self.assertEqual(b.view(now=0)["age_s"], 0, "a clock that went back never shows a negative age")
        self.assertEqual([b.ago(s) for s in (5, 600)], ["just now", "10 minutes ago"], "never 'just now ago'")

    def test_an_offline_refresh_right_after_one_never_says_just_now_ago(self):
        b.refresh(HW, fetch=self.hub([]), now=1000.0)
        out = b.refresh(HW, fetch=lambda url: None, now=1010.0)
        self.assertEqual(out["state"], "offline")
        self.assertIn("Showing the snapshot from just now.", out["message"])


class TestRefreshDetailsTogether(Base):
    """The file-size requests of a refresh run a few at a time; the snapshot and the counters must not change."""
    hub = TestLists.hub

    def listing(self, url):
        if "author=" in url and "filter=gguf" not in url:
            author = url.split("author=")[1].split("&")[0]
            return [raw(f"{author}/M-{i}-8B", createdAt=f"2026-11-{i + 10:02d}T00:00:00Z") for i in range(12)]
        if "filter=gguf" in url:
            return [copy_of(f"x/C{i}-GGUF", f"someone/C{i}-8B") for i in range(50)]
        return None

    def run_refresh(self, workers, budget, fail=()):
        calls = []
        base = self.hub(calls, listing=self.listing)
        detail = fixture("barometer_detail_ministral.json")

        def fetch(url):
            if "?blobs=true" in url:
                calls.append(url)
                return None if any(f in url for f in fail) else detail
            return base(url)
        self.runs = getattr(self, "runs", 0) + 1                  # a fresh radar folder per run: no earlier snapshot to compare with
        with mock.patch.object(hub, "HUB_WORKERS", workers), mock.patch.dict(os.environ, {"LP_RADAR_DIR": str(self.tmp / f"r{self.runs}")}):
            b.refresh(HW, fetch=fetch, budget=budget, now=1000.0)
            snap = b.load()
        return snap, calls

    def test_snapshot_and_counters_equal_the_one_by_one_run(self):
        lists = len(b._list_plan(b.all_makers()))
        for extra in (0, 3, 10_000):                 # no detail request fits / the budget runs out in the detail phase / enough
            want, want_calls = self.run_refresh(1, lists + extra, fail=("M-1-",))
            got, got_calls = self.run_refresh(4, lists + extra, fail=("M-1-",))
            self.assertEqual(got["status"], want["status"], extra)
            self.assertEqual(got["rows"], want["rows"], extra)
            self.assertEqual(got, want, extra)
            self.assertEqual(sorted(got_calls), sorted(want_calls), extra)
        small, _ = self.run_refresh(4, lists + 3)
        self.assertEqual((small["status"]["requests"], small["status"]["details_wanted"] > 3, small["status"]["details_fetched"] <= 3),
                         (lists + 3, True, True))

    def test_get_many_matches_a_get_loop_when_the_budget_runs_out_midway(self):
        urls = [f"https://hub/u{i}" for i in range(7)]
        answers = {u: ({"n": i} if i != 2 else None) for i, u in enumerate(urls)}
        for used in (0, 3, 7, 9):
            seq = b._Hub(answers.get, 8)
            seq.used = used
            want = []
            for u in urls:
                data, why = seq.get(u)
                if why == b.BUDGET_USED_UP:
                    break
                want.append((data, why))
            many = b._Hub(answers.get, 8)
            many.used = used
            got = many.get_many(urls)
            self.assertEqual(got, want, used)
            self.assertEqual((many.used, many.skipped), (seq.used, seq.skipped), used)
        self.assertEqual(b._Hub(answers.get, 99).get_many([]), [])


BONSAI = "prism-ml/Bonsai-8B-gguf"
BONSAI_FILE = ("Bonsai-8B-Q1_0.gguf", 1_160_000_000)


class TestSearch(Base):
    """Search all of Hugging Face from the New models page: a model from an account the lists do not follow (here
    PrismML's 1-bit Bonsai) is found, rated for this computer and offered like any other row."""

    def hub(self, calls, listing=None, details=None, down=False):
        details = {BONSAI.lower(): detail([BONSAI_FILE], arch="qwen3", total=8_190_000_000)} if details is None else details

        def fetch(url):
            calls.append(url)
            if down:
                return None
            if "?blobs=true" in url:
                repo = unquote(url.split("/api/models/", 1)[1].split("?", 1)[0]).lower()
                return details.get(repo)
            if listing is not None:
                return listing(url)
            if "search=bonsai" in url.lower() or "author=prism-ml" in url:
                return [raw(BONSAI, downloads=90_000, likes=400, tags=["gguf", "base_model:quantized:prism-ml/Bonsai-8B"],
                            gguf={"architecture": "qwen3", "context_length": 65536, "total": 8_190_000_000}),
                        copy_of("NoxNotreve/Bonsai-8B-gguf", "prism-ml/Bonsai-8B", downloads=50)]
            return []
        return fetch

    def test_a_model_from_an_account_no_list_follows_is_found_and_rated(self):
        calls = []
        out = b.search("Bonsai", HW, fetch=self.hub(calls), tps_fn=tps)
        self.assertEqual(out["state"], "done", out)
        self.assertTrue(out["rows"], out)
        row = out["rows"][0]
        self.assertIn("Bonsai-8B", row["name"])
        self.assertEqual(row["label"], "ok", row["text"])
        self.assertEqual(row["best"]["repo"], BONSAI, "the official repo, with real file sizes, before a copy")
        self.assertEqual(row["best"]["quant"], "Q1_0")
        self.assertTrue(row["downloadable"], "a published SHA-256 for its file: offered like any row")
        self.assertEqual(len(out["rows"]), 1, "copies of one model are one row")
        self.assertEqual(out["message"], '1 model on Hugging Face matches "Bonsai".')
        listing = [u for u in calls if "?blobs" not in u]
        self.assertTrue(all("filter=gguf" in u and "pipeline_tag=" not in u for u in listing), listing)
        self.assertIn("search=Bonsai", listing[0])

    def test_a_1_bit_file_says_it_needs_a_recent_llama_cpp(self):
        """Q1_0 is in llama.cpp since April 2026 (ggml-org/llama.cpp pull 21273, CPU; Metal, Vulkan and CUDA followed
        that month): an older llama-server cannot load it, so the row says so (rule 3)."""
        row = b.search("bonsai", HW, fetch=self.hub([]), tps_fn=tps)["rows"][0]
        self.assertIn("April 2026", row["best"]["quant_note"])
        self.assertEqual(hd.quant_note("Q4_K_M"), "")

    def test_several_words_ask_the_hub_for_one_and_keep_rows_with_all(self):
        calls = []
        self.assertTrue(b.search("bonsai 8b", HW, fetch=self.hub(calls), tps_fn=tps)["rows"])
        self.assertTrue(any("search=bonsai" in u for u in calls), calls)
        self.assertEqual(b.search("bonsai 70b", HW, fetch=self.hub([]), tps_fn=tps)["rows"], [])

    def test_an_account_name_also_lists_that_account(self):
        calls = []
        b.search("prism-ml", HW, fetch=self.hub(calls), tps_fn=tps)
        self.assertTrue(any("author=prism-ml" in u for u in calls), calls)
        calls = []
        b.search("prism-ml/Bonsai-8B-gguf", HW, fetch=self.hub(calls), tps_fn=tps)
        self.assertTrue(any("author=prism-ml" in u and "search=Bonsai-8B-gguf" in u for u in calls), calls)

    def test_nothing_found_says_where_it_looked(self):                                          # rule 5
        out = b.search("nosuchmodel", HW, fetch=self.hub([], listing=lambda u: []), tps_fn=tps)
        self.assertEqual(out["state"], "done")
        self.assertEqual(out["rows"], [])
        self.assertIn("nosuchmodel", out["message"])
        self.assertTrue(out["looked"] and all(x["found"] == 0 for x in out["looked"]), out["looked"])

    def test_no_answer_from_the_hub_is_said(self):
        out = b.search("bonsai", HW, fetch=self.hub([], down=True), tps_fn=tps)
        self.assertEqual(out["state"], "offline")
        self.assertEqual(out["rows"], [])
        self.assertTrue(out["message"])

    def test_a_search_stays_within_its_budget(self):
        calls = []
        many = lambda u: [copy_of(f"q{i}/Model{i}-8B-GGUF", f"base{i}/Model{i}-8B") for i in range(40)]
        b.search("model", HW, fetch=self.hub(calls, listing=many, details={}), tps_fn=tps)
        self.assertLessEqual(len(calls), b.SEARCH_BUDGET)

    def test_a_bad_query_is_refused_before_any_request(self):
        for q in ("", "   ", "x" * 101, None, 5, "a&b=c", "../etc"):
            calls = []
            with self.subTest(q):
                self.assertEqual(b.search(q, HW, fetch=self.hub(calls), tps_fn=tps)["state"], "error")
                self.assertEqual(calls, [])

    def test_a_search_does_not_change_the_saved_lists(self):
        b.search("bonsai", HW, fetch=self.hub([]), tps_fn=tps)
        self.assertIsNone(b.load())


class TestHardwareNote(Base):
    """A refresh saves the hardware its list was rated for (hw_sig) and what changed (hw_note); the view says when the
    saved list was made for other hardware (stale_hw)."""
    hub = TestLists.hub

    def test_a_refresh_saves_the_hardware_and_says_what_changed(self):
        ms.save_hw(Hw(ram_mb=16384, cores=8, gpu_kind="none"))
        out = b.refresh(HW, fetch=self.hub([]), now=1000.0)
        snap = b.load()
        self.assertEqual(snap["hw_sig"], HW.sig())
        self.assertEqual(snap["hw_note"], "Memory 16 GB -> 32 GB")
        self.assertIn("Memory 16 GB -> 32 GB", out["message"], "the change is said after a refresh")
        b.refresh(HW, fetch=self.hub([]), now=2000.0)
        self.assertEqual(b.load()["hw_note"], "", "no change, nothing to say")

    def test_the_view_says_when_the_list_was_made_for_other_hardware(self):
        b.refresh(HW, fetch=self.hub([]), now=1000.0)
        self.assertFalse(b.view(now=1100.0, hw=HW)["stale_hw"])
        self.assertTrue(b.view(now=1100.0, hw=Hw(ram_mb=8192, cores=4, gpu_kind="none"))["stale_hw"])
        self.assertFalse(b.view(now=1100.0)["stale_hw"], "without a machine to compare with, nothing is called stale")

    def test_memory_read_a_few_megabytes_differently_is_not_stale(self):
        b.refresh(HW, fetch=self.hub([]), now=1000.0)
        same = Hw(ram_mb=HW.ram_mb - 90, cores=HW.cores, gpu_kind=HW.gpu_kind)
        self.assertFalse(b.view(now=1100.0, hw=same)["stale_hw"])

    def test_a_note_the_page_was_holding_is_put_in_the_snapshot(self):
        """The page notices a changed machine when it starts; the next refresh carries that note (hw_note=)."""
        out = b.refresh(HW, fetch=self.hub([]), now=1000.0, hw_note="Memory 16 GB -> 32 GB")
        self.assertEqual(b.load()["hw_note"], "Memory 16 GB -> 32 GB")
        self.assertIn("Memory 16 GB -> 32 GB", out["message"])


OLLAMA_PAGE = FIXTURES / "ollama_library.html"


class TestOllama(Base):
    """The Ollama tab: which models are popular on ollama.com, for viewing only. One GET of the library page per
    refresh, outside the Hub's request budget. Nothing here ever offers a download."""
    hub = TestLists.hub

    def ollama_refresh(self, page, env="1", calls=None, now=1000.0, hf_listing=None):
        """One refresh with Ollama's page answered by `page` (a string, None for no answer, or an exception)."""
        calls = [] if calls is None else calls

        def fetch_text(url):
            calls.append(url)
            if isinstance(page, BaseException):
                raise page
            return page
        with mock.patch.dict(os.environ, {b.OLLAMA_ENV: env}):
            out = b.refresh(HW, fetch=self.hub([], listing=hf_listing), fetch_text=fetch_text, now=now)
        return out, b.load()

    def test_ollama_library_page_is_parsed(self):                                              # O2
        rows, note = b.parse_ollama_library(OLLAMA_PAGE.read_text(encoding="utf-8"))
        self.assertEqual(len(rows), 10)
        self.assertEqual(rows[0], {"name": "deepseek-r1", "pulls": 7_800_000, "pulls_text": "7.8M", "hf_key": None})
        self.assertEqual(rows[2]["pulls"], 4_100_000, "4.1M is 4,100,000 pulls")
        self.assertEqual(rows[-1], {"name": "smollm2", "pulls": 310_000, "pulls_text": "310K", "hf_key": None})
        self.assertNotIn("Download", [r["name"] for r in rows], "navigation links are not models")
        self.assertEqual([b.parse_pulls(t) for t in ("4.1M", "310K", "1.2B", "1,234", "12", "bad", "")],
                         [4_100_000, 310_000, 1_200_000_000, 1234, 12, 0, 0])
        self.assertIn("10", note)
        self.assertEqual(b.parse_ollama_library("<html></html>")[0], [])

    def test_refresh_asks_ollama_once_outside_the_hub_budget(self):                             # O2
        page = OLLAMA_PAGE.read_text(encoding="utf-8")
        ollama_calls, with_ollama, without_ollama = [], [], []
        out, snap = self.ollama_refresh(page, calls=ollama_calls)
        self.assertEqual(out["state"], "done")
        self.assertEqual(ollama_calls, [b.OLLAMA_LIBRARY], "one request to the Ollama page per refresh")
        self.assertEqual(snap["ollama"]["status"], "ok")
        self.assertEqual(snap["ollama"]["looked"], "https://ollama.com/library?sort=popular")
        self.assertEqual(len(snap["ollama"]["rows"]), 10)
        # The same refresh with Ollama off asks the Hub exactly as often: the page is not part of the budget.
        with mock.patch.dict(os.environ, {b.OLLAMA_ENV: "1"}):
            b.refresh(HW, fetch=self.hub(with_ollama), fetch_text=lambda url: page, now=2000.0)
        with mock.patch.dict(os.environ, {b.OLLAMA_ENV: "0"}):
            b.refresh(HW, fetch=self.hub(without_ollama), now=3000.0)
        self.assertEqual(len(with_ollama), len(without_ollama))
        self.assertLessEqual(len(with_ollama), b.REQUEST_BUDGET)

    def test_a_changed_ollama_page_is_reported_not_silently_empty(self):                        # O3
        changed = "<html><body><div class='grid'><a href='/models/x'>x</a></div></body></html>"
        rows, note = b.parse_ollama_library(changed)
        self.assertEqual(rows, [])
        self.assertIn("couldn't read", note.lower())
        self.assertIn("changed", note.lower(), "the user is told the page may have changed")
        out, snap = self.ollama_refresh(changed)
        self.assertEqual(out["state"], "done", "the Hugging Face part still saves")
        self.assertEqual(snap["ollama"]["status"], "unread")
        self.assertEqual(snap["ollama"]["rows"], [])
        self.assertEqual(snap["ollama"]["note"], note)
        out, snap = self.ollama_refresh(None)
        self.assertEqual((snap["ollama"]["status"], snap["ollama"]["rows"]), ("offline", []))
        self.assertIn("did not answer", snap["ollama"]["note"])
        out, snap = self.ollama_refresh(OSError("boom"))
        self.assertEqual(out["state"], "done", "a failed Ollama step never breaks the Hugging Face part")
        self.assertEqual(snap["ollama"]["status"], "offline")
        calls = []
        out, snap = self.ollama_refresh(OLLAMA_PAGE.read_text(encoding="utf-8"), env="0", calls=calls)
        self.assertEqual((calls, snap["ollama"]["status"]), ([], "off"), "LP_BAROMETER_OLLAMA=0 asks ollama.com nothing")
        self.assertIn("LP_BAROMETER_OLLAMA=0", snap["ollama"]["note"])

    def test_ollama_names_match_hf_only_when_unambiguous(self):                                 # O4
        self.assertEqual(b.normalise_family("Qwen3.5-35B-A3B"), "qwen3.5")
        self.assertEqual(b.normalise_family("google/gemma-3-12b-it"), "gemma3")
        self.assertEqual(b.normalise_family("deepseek-r1"), "deepseekr1")
        self.assertEqual(b.normalise_family("llama3.1"), "llama3.1")
        hf_rows = {
            "unsloth/qwen3.5-35b-a3b-gguf": {"name": "Qwen/Qwen3.5-35B-A3B"},
            "google/gemma-3-12b-it": {"name": "google/gemma-3-12b-it"},
            "google/gemma-3-4b-it": {"name": "google/gemma-3-4b-it"},
            "meta-llama/llama-3.1-8b-instruct": {"name": "meta-llama/Llama-3.1-8B-Instruct"},
        }
        models = [{"name": n, "pulls": 1, "pulls_text": "1", "hf_key": None}
                  for n in ("qwen3.5", "gemma3", "llama3.1", "llama3.2")]
        keys = [m["hf_key"] for m in b.match_ollama(models, hf_rows)]
        self.assertEqual(keys, ["unsloth/qwen3.5-35b-a3b-gguf", None, "meta-llama/llama-3.1-8b-instruct", None],
                         "two candidates for gemma3 is not a match; no candidate for llama3.2 is not a match")

    def test_ollama_rows_never_offer_a_download(self):                                          # O5
        page = OLLAMA_PAGE.read_text(encoding="utf-8")
        out, snap = self.ollama_refresh(page)
        self.assertEqual(out["state"], "done")
        section = snap["ollama"]
        self.assertEqual(set(section), {"status", "note", "looked", "rows"})
        self.assertTrue(section["rows"])
        for row in section["rows"]:
            self.assertEqual(set(row), {"name", "pulls", "pulls_text", "hf_key"}, "a row carries only what is shown")
        text = json.dumps(section["rows"]).lower()
        for word in ("download", "sha", "file", "repo", "size", "http", "ollama pull", "downloadable"):
            self.assertNotIn(word, text, f"an Ollama row must never carry {word!r}")

    def test_a_huge_digit_run_in_the_library_page_parses_fast(self):                           # review 1
        """Untrusted HTML: a link followed by 200k digits must not make the pull-count search quadratic."""
        import time
        html = '<a href="/library/x">' + "1" * 200_000
        t = time.perf_counter()
        rows, _ = b.parse_ollama_library(html)
        self.assertLess(time.perf_counter() - t, 1.0)
        self.assertEqual(rows, [])
        self.assertEqual(b.parse_ollama_library('<a href="/library/x"> 4.1M Pulls')[0][0]["pulls"], 4_100_000)

    def test_a_pull_count_far_after_its_link_is_not_that_models(self):                         # mutation M7a
        """Only the window after a link is searched: a count 3000 characters on is not this model's (and the search
        stays bounded however long the gap between two links is)."""
        far = '<a href="/library/x">' + " " * 3000 + "4.1M Pulls"
        self.assertEqual(b.parse_ollama_library(far)[0], [])
        near = '<a href="/library/x">' + " " * 100 + "4.1M Pulls"
        self.assertEqual([r["name"] for r in b.parse_ollama_library(near)[0]], ["x"])

    def test_at_most_twenty_ollama_models_are_kept(self):                                       # mutation M7b
        html = "".join(f'<a href="/library/m{i}"> {i + 1}K Pulls ' for i in range(30))
        rows, _ = b.parse_ollama_library(html)
        self.assertEqual(len(rows), b.OLLAMA_ROWS)
        self.assertEqual(b.OLLAMA_ROWS, 20)
        self.assertEqual(rows[0]["name"], "m0", "page order")


if __name__ == "__main__":
    unittest.main()
