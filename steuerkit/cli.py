"""Command line: init -> advise -> ingest -> review -> intake -> estimate -> package, per tax year with --year.

init, advise, ingest, review and intake work from config.yaml and build the tool-neutral return
work/<year>/return.yaml. estimate computes the income tax from a return file; package turns it into filing
packages: a fill-in guide for Mein ELSTER (default), an entry sheet for commercial tax software, and a Taxfix
entry sheet in screen order. Neither needs config.yaml. You type the values yourself; nothing is submitted.

For the Taxfix adapter, doctor checks the Appium/WebDriverAgent connection to the iPhone, and scripts/phone.py
enters the entry sheet one guarded command at a time; submitting stays with you. demo runs everything offline on
synthetic data, including the packages of each persona.
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import time
from pathlib import Path

from steuerkit.config import Config, load_config
from steuerkit.adapters.taxfix.device.base import Driver
from steuerkit.ledger import Ledger

EXAMPLE = Path(__file__).resolve().parent.parent / "config.example.yaml"


def _load(args: argparse.Namespace) -> Config:
    path = Path(args.config)
    if not path.exists():
        sys.exit(f"{path} not found — run:  python -m steuerkit init")
    cfg = load_config(path)
    if getattr(args, "year", None):
        cfg.tax_year = args.year
    return cfg


def _need_api_key(cfg: Config) -> None:
    if cfg.llm.backend == "claude_code":
        if not shutil.which(cfg.llm.claude_bin):
            sys.exit(f"'{cfg.llm.claude_bin}' not found — install Claude Code or set llm.backend: api.")
        return
    if not os.environ.get("ANTHROPIC_API_KEY"):
        sys.exit("ANTHROPIC_API_KEY is not set (export it in this shell first, or set llm.backend: claude_code).")


def cmd_init(args: argparse.Namespace) -> int:
    target = Path(args.config)
    if target.exists():
        print(f"{target} already exists; not touching it.")
        return 0
    if not EXAMPLE.exists():
        print(f"config.example.yaml not found next to the package ({EXAMPLE}). It is not part of the installed "
              f"package: copy config.example.yaml from the repository to {target} and fill it in.", file=sys.stderr)
        return 1
    shutil.copy(EXAMPLE, target)
    print(f"Wrote {target}. Fill in user_facts (and device.udid, device.xcode_org_id, device.wda_bundle_id "
          "for the phone), then run:  python -m steuerkit advise")
    return 0


def cmd_ingest(args: argparse.Namespace) -> int:
    from steuerkit.ingest.pipeline import run_ingest
    from steuerkit.llm import make_llm

    cfg = _load(args)
    _need_api_key(cfg)
    llm = make_llm(cfg.llm)
    run_ingest(cfg, llm, fresh=args.fresh)
    print(f"Model usage: {llm.usage.as_dict()}")
    print("Next:  python -m steuerkit review")
    return 0


def cmd_review(args: argparse.Namespace) -> int:
    from steuerkit.review import interactive_review, write_review_md

    cfg = _load(args)
    if not cfg.ledger_path.exists():
        sys.exit("No ledger yet — run ingest first.")
    ledger = Ledger.load(cfg.ledger_path)

    def save() -> None:
        ledger.save(cfg.ledger_path)
        write_review_md(ledger, cfg.work_dir / "review.md")

    if args.plan:
        from steuerkit.plan import run_plan

        run_plan(ledger, Path(args.plan), save)
    interactive_review(ledger, save, bulk_threshold=args.threshold,
                       answers_path=cfg.work_dir / "question-answers.yaml")
    return 0


def cmd_advise(args: argparse.Namespace) -> int:
    from steuerkit.advise.advisor import run_advise
    from steuerkit.llm import make_llm

    cfg = _load(args)
    _need_api_key(cfg)
    llm = make_llm(cfg.llm)
    run_advise(cfg, llm, rounds=args.rounds, ask=not args.no_questions)
    print(f"Model usage: {llm.usage.as_dict()}")
    return 0


def cmd_intake(args: argparse.Namespace) -> int:
    from steuerkit.intake import cmd_intake as run

    return run(args)


def _read_return(path: str):
    from pydantic import ValidationError

    from steuerkit.model import load_return

    p = Path(path)
    if not p.is_file():
        sys.exit(f"{p} not found")
    try:
        return load_return(p)
    except ValidationError as e:
        sys.exit(f"{p} is not a valid return:\n{e}")


def cmd_estimate(args: argparse.Namespace) -> int:
    from steuerkit.estimate import compare_filing, estimate, render_markdown

    ret = _read_return(args.return_file)
    if args.compare and ret.filing != "joint":
        sys.exit("--compare needs a joint return (filing: joint)")
    md = render_markdown(estimate(ret), compare_filing(ret) if args.compare else None)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(md, encoding="utf-8")
        print(f"Wrote {out}")
    else:
        print(md)
    return 0


def cmd_package(args: argparse.Namespace) -> int:
    from steuerkit.adapters.base import ADAPTERS, IdentifierInPackage, render_all

    ret = _read_return(args.return_file)
    targets = list(ADAPTERS) if args.target == "all" else [args.target]
    out = Path(args.out) if args.out else Path("work") / str(ret.year) / "package"
    try:
        files = render_all(ret, out, targets)
    except IdentifierInPackage as e:
        print(f"nothing written: {e}", file=sys.stderr)
        return 1
    for f in files:
        print(f)
    return 0


def cmd_demo(args: argparse.Namespace) -> int:
    from steuerkit.adapters.base import render_all
    from steuerkit.demo import run_demo
    from steuerkit.demo.personas import PERSONAS

    unknown = [n for n in args.persona or [] if n not in PERSONAS]
    if unknown:
        sys.exit(f"unknown persona(s) {', '.join(unknown)}; choose from {', '.join(PERSONAS)}")
    return run_demo(Path(args.out), personas=args.persona or None,
                    render_packages=lambda ret, folder: render_all(ret, folder))


def _driver(cfg: Config) -> Driver:
    from steuerkit.adapters.taxfix.device.ios_appium import IOSAppiumDriver

    return IOSAppiumDriver(cfg.device)


def cmd_doctor(args: argparse.Namespace) -> int:
    cfg = _load(args)
    print(f"Connecting to Appium at {cfg.device.appium_url}, device {cfg.device.udid or '(udid missing!)'} ...")
    print("(the first run builds WebDriverAgent with Xcode; that can take a few minutes)")
    drv = _driver(cfg)
    t0 = time.time()
    drv.start()
    print(f"Session up in {time.time() - t0:.0f}s, screen {drv.size[0]:.0f}x{drv.size[1]:.0f}pt")
    try:
        if not drv.app_in_foreground():
            drv.activate_app()
            time.sleep(2)
        print(f"Taxfix in foreground: {drv.app_in_foreground()}")
        t1 = time.time()
        screen = drv.snapshot()
        print(f"Snapshot in {time.time() - t1:.1f}s — {len(screen.elements)} elements\n")
        print(screen.render())
        if screen.screenshot:
            out = cfg.work_dir / "doctor.jpg"
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(screen.screenshot)
            print(f"\nScreenshot: {out}")
    finally:
        drv.stop()
    print("\nIf the element list matches what's on the phone, you're ready for scripts/phone.py.")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="steuerkit", description=__doc__)
    p.add_argument("-c", "--config", default="config.yaml")
    p.add_argument("--year", type=int, help="tax year to work on (default: tax_year in config.yaml)")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init", help="create config.yaml from the example")
    a = sub.add_parser("advise", help="analyse all years and statements for savings/obligations and ask you")
    a.add_argument("--rounds", type=int, default=2, help="analyse → ask → re-analyse rounds (default 2)")
    a.add_argument("--no-questions", action="store_true", help="analyse only; list questions in advice.md")
    i = sub.add_parser("ingest", help="read documents + statements into work/<year>/ledger.json")
    i.add_argument("--fresh", action="store_true", help="ignore the previous ledger (loses review decisions)")
    r = sub.add_parser("review", help="confirm/reject/edit facts and answer open questions")
    r.add_argument("--threshold", type=float, default=0.9, help="confidence for bulk-confirming document facts")
    r.add_argument("--plan", metavar="FILE", help="markdown guide with decision rows to apply first (one y/N)")
    n = sub.add_parser("intake", help="build the tool-neutral return work/<year>/return.yaml (asks only what the "
                                      "ledger, an existing return and your profile can't answer)")
    n.add_argument("--out", metavar="FILE", help="write the return here instead of work/<year>/return.yaml")
    e = sub.add_parser("estimate", help="estimate the income tax of a return file (no config needed)")
    e.add_argument("return_file", metavar="RETURN.yaml")
    e.add_argument("--compare", action="store_true", help="joint return: compare with separate assessment")
    e.add_argument("--out", metavar="FILE", help="write the markdown here instead of printing it")
    k = sub.add_parser("package", help="write filing packages for a return file (no config needed)")
    k.add_argument("return_file", metavar="RETURN.yaml")
    k.add_argument("--target", choices=("elster", "generic", "taxfix", "all"), default="elster",
                   help="Mein ELSTER fill-in guide (default), generic entry sheet, Taxfix entry sheet, or all")
    k.add_argument("--out", metavar="DIR", help="output folder (default work/<year>/package)")
    d = sub.add_parser("demo", help="offline demo on synthetic data (no phone, model or config needed)")
    d.add_argument("--out", default="work/demo", help="output folder, recreated on every run (default work/demo)")
    d.add_argument("--persona", action="append", metavar="NAME",
                   help="run only this persona (repeatable; default: all)")
    sub.add_parser("doctor", help="check the Appium/WebDriverAgent connection and show the current screen")
    args = p.parse_args(argv)
    return {"init": cmd_init, "advise": cmd_advise, "ingest": cmd_ingest, "review": cmd_review,
            "intake": cmd_intake, "estimate": cmd_estimate, "package": cmd_package, "doctor": cmd_doctor,
            "demo": cmd_demo}[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
