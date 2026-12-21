#!/usr/bin/env python3
"""Poll approved issues once, watch the queue, or inspect local progress."""
import argparse
import json
import sys
import time
from contextlib import closing
from pathlib import Path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--repo", required=True, metavar="OWNER/NAME")
    parser.add_argument("--state", required=True, type=Path, help="Local SQLite database")
    parser.add_argument("--config", type=Path, help="JSON file with coder and reviewer argv arrays and optional timeout")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--status", action="store_true", help="Print local status without polling")
    parser.add_argument("--details", action="store_true", help="Include private feedback with --status")
    mode.add_argument("--watch", action="store_true", help="Poll repeatedly until interrupted")
    parser.add_argument("--interval", type=int, help="Seconds between polls in watch mode (default 60)")
    args = parser.parse_args(argv)
    if args.details and not args.status:
        parser.error("--details requires --status")
    if str(args.state) == ":memory:" or str(args.state).startswith("file:"):
        parser.error("--state must name a persistent SQLite file")
    if args.interval is not None and (not args.watch or args.interval < 1):
        parser.error("--interval requires --watch and a positive number of seconds")

    github = provider = None
    if not args.status:
        if not args.config:
            parser.error("--config is required to poll")
        from agent_github import GitHub
        from agent_provider import Provider

        try:
            settings = json.loads(args.config.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            parser.error("Cannot read --config as UTF-8 JSON")
        commands = {"coder", "reviewer"}
        if not isinstance(settings, dict) or set(settings) not in (commands, commands | {"timeout"}):
            parser.error("--config requires coder and reviewer and accepts an optional timeout")
        try:
            provider = Provider(**settings)
        except ValueError:
            parser.error("Use distinct coder and reviewer argument lists and a positive integer timeout")
        try:
            github = GitHub(args.repo)
        except ValueError:
            parser.error("Use --repo OWNER/NAME")

    from agent_worker import Worker

    action = "open queue"
    try:
        with closing(Worker(args.state, args.repo, github, provider)) as worker:
            while True:
                if not args.status:
                    action = "poll GitHub and run worker"
                    worker.poll()
                action = "print status"
                records = worker.status(details=True) if args.details else worker.status()
                print(json.dumps(records, allow_nan=False), flush=True)
                if not args.watch:
                    return 0
                action = "wait for next poll"
                time.sleep(args.interval or 60)
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        # Remote errors and provider output can contain private text.
        print(f"Cannot {action} ({type(exc).__name__}). Check --state and --status.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
