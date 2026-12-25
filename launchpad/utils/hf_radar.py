"""`launchpad radar`: the New models list (the model barometer) in a terminal, and the terminal download.

The list itself is made by barometer.py, the one engine for "what is new on Hugging Face, and does it run here?". This
module only reads its saved snapshot (barometer.load), asks for a refresh when told to (barometer.refresh), and shows
the same views, filters and sorts as the page (barometer.select). With no list option it opens the page.

`--download REPO [--file FILE]` fetches one model with live progress, the same download the setup page starts
(downloads.run: every part needs a published SHA-256, a stopped download continues). It is also the resume command
the setup page prints.
Standard library only; network only through hub.http_json (the repo's file list) and barometer.refresh.
"""
from __future__ import annotations

import argparse
import json
import platform
import sys
import urllib.parse

import barometer
import bench
import downloads
import hardware
import hf_discover
import hub
import model_setup
import one_model
import state
import term
import ui_server

HF_API = f"{hub.HF_API}/models"        # the HF_API setting, as for setup and the barometer

# The words for each label, as the page writes them (ui/barometer/index.html LABELS).
LABEL_WORDS = {"ok": "Runs well", "tight": "Tight fit", "slow": "Slow", "big": "Too big", "nogguf": "No GGUF yet", "gated": "Licence first",
               "newer": "Needs newer llama.cpp", "unknown": "Size not listed"}
VIEW_TITLES = {"runs": "Runs on this computer", "makers": "Newest from the makers",
               "trending": "Trending GGUF models on Hugging Face", "europe": "Made in Europe"}
FAMILY_NAMES = {"qwen": "Qwen", "llama": "Llama", "deepseek": "DeepSeek", "gemma": "Gemma", "mistral": "Mistral",
                "phi": "Phi"}
GOOD_FOR_NAMES = {"coding": "Coding", "reasoning": "Reasoning", "agentic": "Agents", "creative": "Creative",
                  "chat": "Chat"}


# --- The list in a terminal ---------------------------------------------------------------------------------------
def _list_name(lid: str) -> str:
    if lid == barometer.TRENDING:
        return "Hugging Face, trending"
    kind, _, name = lid.partition(":")
    return f"{name}, newest" if kind == "maker" else f"{name}, trending"


def render_rows(rows: list, title: str, age_s, limit: int) -> str:
    """One model in two lines: its name and verdict, then its file, maker, date and what it is for."""
    count = f"{len(rows)} model{'' if len(rows) == 1 else 's'}"
    lines = [f"{title} ({count})" if age_s is None else f"{title} (list from {barometer.ago(age_s)}, {count})", ""]
    if not rows:
        lines.append("  Nothing matches. Remove a filter, or choose another view (--view).")
    for i, r in enumerate(rows[:limit], 1):
        best = r.get("best") or {}
        lines.append(f"{i:>3}. {r.get('name', r.get('key', ''))}")
        verdict = LABEL_WORDS.get(r.get("label"), LABEL_WORDS["unknown"])
        text = str(r.get("text") or "")
        text = text[len(verdict) + 2:] if text.startswith(verdict + ": ") else text      # "Runs well: about 8 tokens/s"
        lines.append(f"     {verdict}" + (f" · {text}" if text and text != verdict else ""))
        bits = []
        if best.get("quant") and best.get("size"):
            bits.append(f"{best['quant']}, {term.human_size(best['size'])}" + (" (estimated)" if r.get("estimated") else ""))
        bits += [x for x in (r.get("maker"), r.get("created")) if x]
        kinds = ", ".join(GOOD_FOR_NAMES[k] for k in r.get("good_for") or [] if k in GOOD_FOR_NAMES)
        if kinds:
            bits.append(f"good for {kinds.lower()}")
        if r.get("moe"):
            bits.append("mixture of experts")
        if bits:
            lines.append("     " + " · ".join(bits))
        if best.get("quant_note"):
            lines.append("     " + best["quant_note"])
    if len(rows) > limit:
        lines.append(f"  ... and {len(rows) - limit} more (--limit {len(rows)} shows all)")
    return "\n".join(lines)


def render_changes(m: dict) -> str:
    """barometer.movers as text: what is new, what moved and what left each list since the refresh before."""
    if not m.get("available"):
        return f"What changed: {m.get('reason') or 'nothing to compare yet.'}"
    lines = ["What changed since the refresh before", ""]
    sections = (("new", "New in a list", lambda x: f"#{x['to']}"),
                ("up", "Moved up", lambda x: f"#{x['from']} to #{x['to']}"),
                ("down", "Moved down", lambda x: f"#{x['from']} to #{x['to']}"),
                ("gone", "Left a list", lambda x: f"was #{x['from']}"))
    for key, title, where in sections:
        items = m.get(key) or []
        if items:
            lines.append(f"{title} ({len(items)}):")
            lines += [f"  {x.get('name', x.get('key'))}  ({_list_name(x.get('list', ''))}, {where(x)})" for x in items[:15]]
            if len(items) > 15:
                lines.append(f"  ... and {len(items) - 15} more")
            lines.append("")
    if len(lines) == 2:
        lines.append("Nothing changed in the lists.")
    return "\n".join(lines).rstrip()


def _no_list(system: str) -> str:
    return (f"No list saved yet. {term.launchpad_launcher(system, 'radar')} --refresh asks Hugging Face "
            f"(about {barometer.REQUEST_BUDGET} requests) and saves one.")


# --- The terminal download ----------------------------------------------------------------------------------------
def fetch_repo_details(repo_id: str, revision: str = "main") -> dict | None:
    """A repo's Hub answer with its file list and sizes (?blobs=true); None when there was no answer."""
    suffix = f"/revision/{revision}" if revision != "main" else ""
    data = hub.http_json(f"{HF_API}/{urllib.parse.quote(repo_id)}{suffix}?blobs=true")
    return data if isinstance(data, dict) else None


def evaluate_repo(repo_meta: dict, siblings: list, hw: hardware.Hw, ctx: int = 4096,
                  requested_file: str | None = None) -> dict | None:
    """Assess the requested GGUF file set, or pick the best one, using hf_discover's fit engine."""
    repo_id = repo_meta.get("id") or repo_meta.get("modelId")
    if not repo_id:
        return None
    detail = dict(repo_meta, siblings=siblings)
    ev, reason = hf_discover.evaluate_repo(repo_id, detail, hw, bench.tps_fn(hw), ctx=ctx, keep_misses=True,
                                          requested_file=requested_file)
    if not ev:
        return None
    f = ev.get("file") or (ev.get("files")[0][0] if ev.get("files") else f"{ev['name']}.gguf")
    return {"repo": repo_id, "name": ev["name"], "file": f, "files": ev.get("files") or [(f, ev["size"])],
            "quant": ev["quant"], "size_bytes": ev["size"], "fit": reason or ev["rating"], "fit_mode": ev["mode"],
            "tps": ev["tps"], "need_mb": ev["need_mb"], "note": ev["rating_note"]}


def download_model_cli(repo_or_url: str, custom_file: str | None = None) -> int:
    """Download a model from the terminal with progress, updating .launchpad-state (the page shows the same)."""
    raw = repo_or_url.strip().rstrip("/")
    repo, revision, pin = raw, "main", None
    candidate = "//" + raw if raw.startswith("huggingface.co/") else raw
    try:
        url = urllib.parse.urlsplit(candidate)
    except ValueError:
        print("Invalid Hugging Face URL.")
        return 1
    if url.hostname == "huggingface.co":
        parts = url.path.strip("/").split("/", 4)
        repo = "/".join(parts[:2])
        if len(parts) >= 3 and parts[2] == "resolve":
            if len(parts) != 5:
                print("A Hugging Face resolve URL needs a revision and a GGUF file path.")
                return 1
            revision, custom_file = parts[3], urllib.parse.unquote(parts[4])
    if custom_file is not None and not hub.hf_name_ok(repo, custom_file):
        print(f"Not a plain Hugging Face name: {repo!r} / {custom_file!r}.")
        return 1
    if revision != "main":
        pin = model_setup.catalog_pin(repo, [(custom_file, 0)])
        if not pin or revision != pin[0]:
            print(f"Unsupported Hugging Face revision {revision!r}. Use main or the catalog's pinned revision.")
            return 1

    hw = hardware.detect_hw()
    print(f"Fetching repository details from Hugging Face for {repo}...")
    meta = fetch_repo_details(repo, revision) if pin else fetch_repo_details(repo)
    if not meta:
        # No answer is not "no such model": say which (the network, a refusal of the site, a missing name).
        print(f"Could not fetch details for {repo} from Hugging Face.")
        print(hub.last_failure())
        return 1
    siblings = meta.get("siblings") or []
    match = (evaluate_repo(meta, siblings, hw, requested_file=custom_file) if custom_file is not None
             else evaluate_repo(meta, siblings, hw))
    if not match:
        if custom_file is not None:
            print(f"Could not find or evaluate a complete compatible GGUF for {repo}: {custom_file!r}.")
        else:
            print(f"Could not find or evaluate a compatible GGUF for {repo}.")
        print("Verify repository name or check if the repository is private or gated.")
        return 1

    fit = match.get("fit", "ok")
    if fit not in hf_discover.RATINGS:    # a miss is kept so it can be explained; it is never downloaded here
        need = match.get("need_mb") or 0
        target = f"{repo} / {custom_file}" if custom_file is not None else repo
        print(f"Not downloaded: {target} does not fit this machine ({fit}). It needs about {need} MB of memory; "
              f"this machine can offer about {hf_discover.budget_mb(hw)} MB"
              + (" and it would run too slowly." if fit == "too-slow" else "."))
        return 1

    if match.get("note"):
        print(match["note"])

    fname = match["file"]
    size = match["size_bytes"]
    files = match.get("files") or [(fname, size)]
    pin = pin or model_setup.catalog_pin(repo, files)
    dl_url = hub.hf_resolve_url(repo, fname, pin[0] if pin else "main")
    # Running this again continues the partial .part file; a curl command would start a different file from zero.
    radar_launcher = term.launchpad_launcher(platform.system(), "radar")
    resume_cmd = f'{radar_launcher} --download "{repo}"' + (f' --file "{fname}"' if custom_file is not None else "")
    if revision != "main":
        resume_cmd = f'{radar_launcher} --download "{hub.hf_resolve_url(repo, fname, revision)}"'

    def banner():
        """Said once the checksum gate has passed, so a refused download shows only its refusal."""
        print("=" * 80)
        print("  LLAMA-CPP LAUNCHPAD - TERMINAL DOWNLOAD")
        print("=" * 80)
        print(f"  Repository:      {repo}")
        print(f"  Target File:     {fname}")
        print(f"  Size:            {term.human_size(size)}")
        print(f"  Quantization:    {match.get('quant', 'Unknown')}")
        print(f"  Execution Mode:  {match.get('fit_mode', 'cpu').upper()} (~{match.get('tps', 0)} tok/s)")
        print(f"  Direct Link:     {dl_url}")
        print(f"  Resume Command:  {resume_cmd}")
        print("=" * 80)
        print("Starting download into models/ (live progress synchronized with setup UI)...")

    # downloads.run: the gate (every part has a published SHA-256, or nothing is written), the parts (skipping those
    # already here) and the dl_* state the setup page shows (throttled, exact at the end of each part).
    with state.model_download_lock() as why:
        if why:
            print(why)
            return 1
        got = downloads.run(repo, files, on_start=banner, pin=pin,
                            track={**state.track(match.get("name") or repo), "dl_file": fname, "dl_total": size})
        if got.error:
            if got.error not in ("hub-unreachable", "no-checksum", "changed"):        # a refusal was already said, and left nothing to continue
                print("\nDownload failed or interrupted. What was downloaded is kept.")
                print("To continue where it stopped, run:")
                print(f"  {resume_cmd}")
            return 1
        paths = got.paths
        bench.record_installed(match.get("name") or repo.split("/")[-1], repo, size)

        def testing():
            state.update({"dl_active": "0", "dl_state": "testing", "dl_done": size, "dl_total": size})
            print("\nDownload complete! Benchmarking speed with llama-bench...")
        rc, word = one_model.speed_test(bench.check_model_speed, testing, paths[0], size, hw)
        tps = state.get_int("measured_tps") if rc == 0 else 0
        state.update({"dl_active": "0", "dl_state": "done", "dl_bench": word})
    if rc is not None:
        print(f"Speed test result: ~{tps} tokens/s")
    srv = term.launchpad_launcher(platform.system(), "serve")
    print(f"Launch your server now with:\n  {srv}")
    return 0


def hub_search_cli(text: str, as_json: bool, limit: int) -> int:
    """`launchpad radar --hub TEXT`: barometer.search, printed like the list. 0 found or not, 1 no answer, 2 a bad query."""
    found = barometer.search(text, hardware.detect_hw())
    if found["state"] != "done":
        print(found["message"])
        return 1 if found["state"] == "offline" else 2
    if as_json:
        print(json.dumps(found["rows"][:limit], indent=2))
        return 0
    print(found["message"] + "\n")
    if found["rows"]:
        print(render_rows(found["rows"], f"Hugging Face search for \"{' '.join(text.split())}\"", None, limit))
    return 0


# --- Command line -------------------------------------------------------------------------------------------------
def main(argv: list | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="launchpad radar",
        description="New models on Hugging Face, rated for this computer (the New models page, in a terminal). "
                    "With no option it opens the page.")
    p.add_argument("--list", "--cli", "--dashboard", action="store_true", dest="list",
                   help="print the list here instead of opening the page")
    p.add_argument("--refresh", "--sync", action="store_true", dest="refresh",
                   help=f"ask Hugging Face for a fresh list first (about {barometer.REQUEST_BUDGET} requests)")
    p.add_argument("--changes", "--history", "--diff", action="store_true", dest="changes",
                   help="what changed since the refresh before")
    p.add_argument("--view", choices=barometer.VIEWS, default="runs",
                   help="runs: runs on this computer (default); makers: newest from the makers; "
                        "trending: trending GGUF models; europe: made in Europe")
    p.add_argument("--search", default="", help="words that must all be in the name, maker, quantization or source")
    p.add_argument("--hub", metavar="TEXT", help="search all of Hugging Face (not only the lists) and rate what it "
                                                 "finds for this computer; nothing is saved")
    p.add_argument("--family", choices=sorted(FAMILY_NAMES), help="only one model family (read from the name)")
    p.add_argument("--good-for", "--cluster", dest="good_for", choices=list(barometer.GOOD_FOR) + ["all"],
                   help="only models whose name says what they are for")
    p.add_argument("--moe", action="store_true", help="only mixtures of experts")
    p.add_argument("--gpu-only", action="store_true", help="only models that run fully on the graphics card")
    p.add_argument("--sort", choices=barometer.SORTS, default="list",
                   help="list: the view's own order (default); popular, newest, fastest, smallest, name")
    p.add_argument("--limit", type=int, default=15, help="models to print (default 15)")
    p.add_argument("--json", action="store_true", help="print the selected rows as JSON")
    p.add_argument("--ui", action="store_true", help="open the page (also after printing)")
    p.add_argument("--port", type=int, default=8765, help="port of the setup page")
    p.add_argument("--no-browser", action="store_true", help="start the page without opening a browser")
    p.add_argument("--download", metavar="REPO", help="download a model by repo id or URL, with live progress")
    p.add_argument("--file", metavar="FNAME", help="with --download: the GGUF file to download")
    args = p.parse_args(argv)

    if args.download:
        return download_model_cli(args.download, custom_file=args.file)
    if args.hub is not None:
        return hub_search_cli(args.hub, args.json, args.limit)
    filtered = bool(args.search or args.family or (args.good_for and args.good_for != "all") or args.moe
                    or args.gpu_only or args.sort != "list" or args.view != "runs")
    printing = args.list or args.json or args.refresh or args.changes or filtered
    if printing:
        hw = hardware.detect_hw()
        if args.refresh:
            print(f"Asking Hugging Face for new models, rated for this computer ({hw.ram_mb // 1024} GB RAM)...",
                  file=sys.stderr if args.json else sys.stdout)
            done = barometer.refresh(hw)
            print(done.get("message") or done.get("state", ""), file=sys.stderr if args.json else sys.stdout)
        view = barometer.view(hw=hw)
        snap = view["snapshot"]
        if snap is None:
            print(_no_list(platform.system()))
            return 1
        if args.changes:
            if args.json:
                print(json.dumps(snap.get("movers") or {}, indent=2))
            else:
                print(render_changes(snap.get("movers") or {}))
        else:
            rows = barometer.select(snap, view=args.view, search=args.search, family=args.family or "",
                                    good_for="" if args.good_for in (None, "all") else args.good_for, moe=args.moe,
                                    gpu_only=args.gpu_only, sort=args.sort)
            if args.json:
                print(json.dumps(rows[:args.limit], indent=2))
            else:
                if view["stale_hw"]:
                    print("This list was rated for other hardware: --refresh rates it for this computer.\n")
                print(render_rows(rows, VIEW_TITLES[args.view], view["age_s"], args.limit))
        if not args.ui:
            return 0
    return ui_server.serve(model_setup, port=args.port, open_browser=not args.no_browser,
                           initial_hash="barometer" + ("#changes" if args.changes else ""))


if __name__ == "__main__":
    from term import require_python

    require_python()
    sys.exit(main())
