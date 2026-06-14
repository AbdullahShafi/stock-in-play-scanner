"""Command-line interface: `sipscan scan | intraday | midday`."""

from __future__ import annotations

import argparse
import os
import sys

from . import __version__, report, scanner, state
from .config import load_config
from .integrity import assert_safe_for_deploy, default_verify_symbols, run_verify
from .providers import get_provider


def _load_dotenv(path: str) -> None:
    if not path or not os.path.exists(path):
        return
    try:
        from dotenv import load_dotenv  # type: ignore

        load_dotenv(path)
        return
    except ImportError:
        pass
    # Minimal fallback parser (real env vars take precedence).
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def _write_reports(result, cfg):
    d = cfg.output.reports_dir
    os.makedirs(d, exist_ok=True)
    day = result.generated_at[:10]
    md_path = os.path.join(d, f"scan_{day}.md")
    json_path = os.path.join(d, f"scan_{day}.json")
    with open(md_path, "w") as f:
        f.write(report.render_scan_markdown(result))
    with open(json_path, "w") as f:
        f.write(report.render_scan_json(result))
    state_path = state.save_scan(result, cfg)
    return md_path, json_path, state_path


def cmd_scan(args, cfg, provider) -> int:
    result = scanner.run_scan(provider, cfg)
    if args.format == "json":
        print(report.render_scan_json(result))
    elif args.format == "md":
        print(report.render_scan_markdown(result))
    else:
        print(report.render_scan_text(result))
    if not args.no_save:
        md_path, json_path, state_path = _write_reports(result, cfg)
        if args.format == "text":
            print(report.dim(f"  saved → {md_path}  ·  {json_path}  ·  {state_path}"))
    return 0


def cmd_intraday(args, cfg, provider) -> int:
    if args.symbols:
        symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    else:
        latest = state.load_latest(cfg)
        if not latest or not latest.get("top"):
            print("No saved watchlist. Run `sipscan scan` first, or pass --symbols AAA,BBB.")
            return 1
        symbols = latest["top"]
    checks = scanner.run_intraday(provider, cfg, symbols)
    if args.format == "json":
        print(report.render_intraday_json(checks))
    else:
        print(report.render_intraday_text(checks))
    return 0


def cmd_midday(args, cfg, provider) -> int:
    hits = scanner.run_midday(provider, cfg)
    if args.format == "json":
        print(report.render_midday_json(hits))
    else:
        print(report.render_midday_text(hits))
    return 0


def cmd_verify(args, cfg, provider) -> int:
    if args.symbols:
        symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    else:
        symbols = default_verify_symbols(cfg, provider)
    rep = run_verify(provider, cfg, symbols)
    if args.format == "json":
        print(report.render_verify_json(rep))
    else:
        print(report.render_verify_text(rep))
    return 2 if rep.status == "fail" else 0  # non-zero exit gates deployment


def cmd_serve(args, cfg, provider) -> int:
    from .web import serve

    serve(cfg, provider, host=args.host, port=args.port)
    return 0


def build_parser() -> argparse.ArgumentParser:
    # SUPPRESS so these can appear before OR after the subcommand without the
    # subparser's default clobbering a value parsed by the parent. Defaults are
    # resolved in main() via getattr.
    sup = argparse.SUPPRESS
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--provider", default=sup, help="alpaca | sample (overrides config)")
    common.add_argument("--config", default=sup, help="path to config.yaml / config.json")
    common.add_argument("--feed", default=sup, help="iex | sip  (Alpaca data feed)")
    common.add_argument("--env", default=sup, help="path to .env (default: ./.env)")
    common.add_argument("--format", choices=["text", "json", "md"], default=sup)
    common.add_argument("--no-save", action="store_true", default=sup,
                        help="do not write report / state files")

    p = argparse.ArgumentParser(
        prog="sipscan",
        parents=[common],
        description="Stock-in-Play hybrid swing scanner — your Top 3 setups a day.",
    )
    p.add_argument("--version", action="version", version=f"sipscan {__version__}")

    sub = p.add_subparsers(dest="command", required=True)

    sp = sub.add_parser("scan", parents=[common], help="morning Top-3 scan")
    sp.add_argument("--top", type=int, help="watchlist size (default: 3 / config)")

    si = sub.add_parser("intraday", parents=[common],
                        help="confirm opening-range participation for the watchlist")
    si.add_argument("--symbols", help="comma list; default = today's saved Top-3")

    sub.add_parser("midday", parents=[common],
                   help="11am/12pm re-scan for names that ignited after the open")

    sv = sub.add_parser("verify", parents=[common],
                        help="data-integrity check: endpoint reachability + per-symbol data quality")
    sv.add_argument("--symbols", help="comma list to verify; default = benchmarks + a few liquid names")

    ss = sub.add_parser("serve", parents=[common], help="run the web dashboard (browser UI)")
    ss.add_argument("--host", default="127.0.0.1", help="bind host (default 127.0.0.1)")
    ss.add_argument("--port", type=int, default=8000, help="bind port (default 8000)")
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)

    # Resolve SUPPRESS'd flags to their defaults so both flag positions work.
    args.provider = getattr(args, "provider", None)
    args.config = getattr(args, "config", None)
    args.feed = getattr(args, "feed", None)
    args.env = getattr(args, "env", ".env")
    args.format = getattr(args, "format", "text")
    args.no_save = getattr(args, "no_save", False)
    args.symbols = getattr(args, "symbols", None)

    _load_dotenv(args.env)

    cfg = load_config(args.config)
    if args.feed:
        cfg.feed = args.feed
        cfg._raw["feed"] = args.feed
    if args.provider:
        cfg.provider = args.provider
    if getattr(args, "top", None):
        cfg.max_watchlist = args.top

    provider = get_provider(cfg.provider, cfg)
    assert_safe_for_deploy(provider)  # refuse synthetic data when SIP_DEPLOY is set
    handlers = {
        "scan": cmd_scan,
        "intraday": cmd_intraday,
        "midday": cmd_midday,
        "verify": cmd_verify,
        "serve": cmd_serve,
    }
    return handlers[args.command](args, cfg, provider) or 0


if __name__ == "__main__":
    sys.exit(main())
