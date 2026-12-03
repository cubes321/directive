"""Run the full symmetric campaign: every commander on both sides is an LLM.

Usage:
  python play_campaign.py [--turns 3] [--model qwen/qwen3.6-35b-a3b] [--resume]
"""

from __future__ import annotations

import argparse
import asyncio
from dataclasses import replace
from pathlib import Path

from commanders.campaign import Campaign
from commanders.config import load_config
from commanders.llm import LMStudioClient
from commanders.runlog import new_run_dir

ROOT = Path(__file__).parent
SAVE = ROOT / "server" / "saves" / "campaign.json"


def create_run_dirs(logs_root: Path) -> tuple[Path, Path, Path]:
    run_dir = new_run_dir(logs_root)
    campaign_dir = run_dir / "campaign"
    turns_dir = run_dir / "turns"
    campaign_dir.mkdir(parents=True, exist_ok=True)
    turns_dir.mkdir(parents=True, exist_ok=True)
    return run_dir, campaign_dir, turns_dir

BOCK_DIRECTIVES = {
    "guderian": (
        "2nd Panzer Group breaks through on the Minsk axis and drives for the "
        "Dnieper crossings. Bypass resistance where possible; the infantry will "
        "reduce the pockets behind you."
    ),
    "hoth": (
        "3rd Panzer Group attacks through Vilnius toward Vitebsk to form the "
        "northern pincer. Link up with Guderian east of Minsk to close the pocket."
    ),
    "kluge": (
        "4th Army follows the panzer groups, reduces bypassed enemy formations "
        "and keeps the Minsk highway open. Secure the supply corridor."
    ),
    "strauss": (
        "9th Army advances via Grodno and Lida, clears the northern flank and "
        "supports Hoth's pincer."
    ),
    "weichs": (
        "2nd Army remains in army group reserve, following by rail. Mop up the "
        "Bialystok area and guard the southern flank along the Pripyat."
    ),
}


def dispatch_label(dossiers: dict, commander: str) -> str:
    """Who a dispatch is from. The stream carries "staff" every turn and "okh" on
    an objective event; neither has a dossier, so indexing dossiers directly
    crashed this runner on turn 1 of every game."""
    dossier = dossiers.get(commander)
    return f"{dossier.name} ({dossier.side})" if dossier else commander.upper()


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--turns", type=int, default=3)
    parser.add_argument("--model", default=None, help="override config.toml model")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--save", type=Path, default=SAVE, help="save file path")
    parser.add_argument("--no-save", action="store_true", help="do not write a save file")
    args = parser.parse_args()

    config = load_config()
    if args.model:
        config = replace(config, model=args.model)
    run_dir, campaign_log_dir, turn_log_dir = create_run_dirs(ROOT / "logs")
    print(f"Run log: {run_dir}")
    client = LMStudioClient.from_config(config, log_dir=campaign_log_dir)
    if args.resume and args.save.exists():
        campaign = Campaign.load(args.save, client=client, turn_log_dir=turn_log_dir)
        print(f"Resumed campaign at turn {campaign.state.turn}.")
    else:
        campaign = Campaign.new(ROOT / "data", client=client, turn_log_dir=turn_log_dir)

    for _ in range(args.turns):
        turn_no = campaign.state.turn
        print(f"\n{'=' * 60}\nTURN {turn_no} - {campaign.state.date.isoformat()}\n{'=' * 60}")
        result = await campaign.play_turn(BOCK_DIRECTIVES)
        for d in result.dispatches:
            print(f"\n--- {dispatch_label(campaign.dossiers, d['commander'])} ---")
            print(d["text"])
        if result.report.combats:
            print("\nBATTLES:")
            for c in result.report.combats:
                print(
                    f"  {c['region']}: {','.join(c['attackers'])} vs "
                    f"{','.join(c['defenders'])} odds {c['odds']} -> {c['outcome']}"
                    + (" (ENCIRCLED)" if c["encircled"] else "")
                )
        if not args.no_save:
            campaign.save(args.save)
            print(f"\n[saved to {args.save}]")

    print("\nFront line snapshot:")
    axis = sorted({c.location for c in campaign.state.living_corps() if c.side == "axis"})
    print(f"  axis corps at: {', '.join(axis)}")
    print(f"  minsk: {campaign.state.control.get('minsk')}, "
          f"smolensk: {campaign.state.control.get('smolensk')}, "
          f"moscow: {campaign.state.control.get('moscow')}")


if __name__ == "__main__":
    asyncio.run(main())
