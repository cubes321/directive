"""FastAPI server: the theater commander's desk.

A single campaign session per process. The browser talks JSON; the engine and
LLM layer stay behind the Campaign object. The player only ever sees their own
side's corps plus fog-of-war contacts.
"""

from __future__ import annotations

import json
from dataclasses import replace
from functools import lru_cache
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles

from commanders.briefing import build_briefing
from commanders.campaign import Campaign
from commanders.config import load_config
from commanders.llm import LMStudioClient, LMStudioUnavailable
from commanders.runlog import new_run_dir
from engine.fog import visible_enemy_contacts
from engine.supply import default_railhead_on_load, supply_legs
from engine.turn import TurnReport

ROOT = Path(__file__).parent.parent
DATA_DIR = ROOT / "data"
DEFAULT_SAVE = ROOT / "server" / "saves" / "campaign.json"
DISPATCH_HISTORY_LIMIT = 60


class Session:
    """Holds the one live campaign and its configuration."""

    def __init__(self) -> None:
        self.campaign: Campaign | None = None
        self.save_path = DEFAULT_SAVE
        self.use_llm = True
        self.model: str | None = None  # explicit override; None = config.toml
        self.last_report: TurnReport | None = None
        self.last_communiques: list = []
        self.turn_progress: dict | None = None
        self.logs_root = ROOT / "logs"
        self.run_dir: Path | None = None  # this session's per-run log directory

    def _client(self) -> LMStudioClient | None:
        if not self.use_llm:
            return None
        config = load_config()
        if self.model:
            config = replace(config, model=self.model)
        return LMStudioClient.from_config(config, log_dir=self.run_dir / "campaign")

    def _start_run(self) -> None:
        self.run_dir = new_run_dir(self.logs_root)
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.last_report = None
        self.last_communiques = []
        self.turn_progress = None

    def reset(self, save_path: Path | None = None, use_llm: bool = True,
              model: str | None = None, logs_root: Path | None = None) -> None:
        self.campaign = None
        self.last_report = None
        self.last_communiques = []
        self.turn_progress = None
        self.use_llm = use_llm
        self.model = model
        if save_path is not None:
            self.save_path = Path(save_path)
        if logs_root is not None:
            self.logs_root = Path(logs_root)

    def new_game(self) -> Campaign:
        self._start_run()
        self.campaign = Campaign.new(
            DATA_DIR, client=self._client(), turn_log_dir=self.run_dir / "turns"
        )
        return self.campaign

    def reload(self) -> Campaign:
        self._start_run()
        self.campaign = Campaign.load(
            self.save_path, client=self._client(), turn_log_dir=self.run_dir / "turns"
        )
        return self.campaign

    def require_campaign(self) -> Campaign:
        if self.campaign is None:
            if self.save_path.exists():
                return self.reload()
            raise HTTPException(404, "No campaign in progress; POST /api/game/new")
        return self.campaign


_session = Session()


def get_session() -> Session:
    return _session


app = FastAPI(title="Directive")


@app.middleware("http")
async def no_store_static(request, call_next):
    # local single-player dev server: never let the browser serve a stale
    # bundle after an update — always revalidate.
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    return response


@lru_cache(maxsize=1)
def _canonical_coords() -> dict[str, tuple[float, float]]:
    map_data = json.loads((DATA_DIR / "map_agc.json").read_text(encoding="utf-8"))
    return {r["id"]: (r.get("x", 0), r.get("y", 0)) for r in map_data["regions"]}


def _report_dict(report: TurnReport | None) -> dict | None:
    if report is None:
        return None
    return {"turn": report.turn, "movements": report.movements, "combats": report.combats}


def _last_arrows(state, report: TurnReport | None, player_side: str) -> list[dict]:
    """Fog-safe movement and assault vectors from last turn's report."""
    if report is None:
        return []
    arrows: dict[tuple[str, str, str], dict] = {}

    def _bump(src: str, dst: str, kind: str, outcome: str | None = None) -> None:
        key = (src, dst, kind)
        entry = arrows.get(key)
        if entry is None:
            arrows[key] = {
                "from": src,
                "to": dst,
                "kind": kind,
                "count": 1,
                "outcome": outcome,
            }
        else:
            entry["count"] += 1

    for m in report.movements:
        if m.get("bounced") or m.get("arrived") or m.get("held_as_garrison") or m.get("delayed"):
            continue
        src, dst = m.get("from"), m.get("to")
        if not src or not dst or src == dst:
            continue
        corps = state.corps.get(m["corps"])
        if corps is None or corps.side != player_side:
            continue
        _bump(src, dst, "advance")

    for c in report.combats:
        attackers = c.get("attackers") or []
        if not attackers:
            continue
        origins = c.get("attacker_origins") or {}
        first = state.corps.get(attackers[0])
        if first is None:
            continue
        kind = "attack" if first.side == player_side else "enemy_attack"
        outcome = c.get("outcome")
        for cid in attackers:
            src = origins.get(cid)
            if src and src != c["region"]:
                _bump(src, c["region"], kind, outcome=outcome)

    return [arrows[k] for k in sorted(arrows, key=lambda k: (k[2], k[0], k[1]))]


def snapshot(session: Session) -> dict:
    campaign = session.require_campaign()
    state = campaign.state
    side = campaign.player_side

    regions = []
    for r in state.map_data["regions"]:
        coords = _canonical_coords().get(r["id"], (0, 0))
        regions.append(
            {
                "id": r["id"],
                "name": r["name"],
                "terrain": r["terrain"],
                "victory_points": r.get("victory_points", 0),
                # saves embed map_data; older saves may predate presentation
                # fields like coordinates, so fall back to the canonical file
                "x": r.get("x", coords[0]),
                "y": r.get("y", coords[1]),
                "control": state.control[r["id"]],
            }
        )
    edges = [
        {"a": e["between"][0], "b": e["between"][1], "road": e["road"], "rail": e["rail"]}
        for e in state.map_data["edges"]
    ]
    own_corps = [
        {**c.to_dict(), "max_strength": c.max_strength}
        for c in state.corps.values() if c.side == side and not c.is_destroyed
    ]
    player_commanders = []
    for cid in campaign.active_commanders(side):
        d = campaign.dossiers[cid]
        player_commanders.append(
            {
                "id": d.id,
                "name": d.name,
                "role": d.role,
                "traits": d.traits,
                "dynamic": d.dynamic,
                "track_record": d.track_record[-6:],
                "corps": [c.id for c in state.corps_for(cid) if not c.is_destroyed],
                "dismissal_cost": campaign.dismissal_cost(cid),
            }
        )
    bench = [
        {"id": campaign.dossiers[cid].id, "name": campaign.dossiers[cid].name,
         "traits": campaign.dossiers[cid].traits, "bio": campaign.dossiers[cid].bio}
        for cid in campaign.benched_commanders(side)
    ]
    own_commander_ids = {d["id"] for d in player_commanders}
    dispatches = [
        d for d in state.dispatches
        if d["commander"] in ("staff", "okh")  # staff report and OKH directives
        # a decrypt is fogged by the side that made it, never by commander id
        or (d["commander"] == "intel" and d.get("side") == side)
        or (d["commander"] in campaign.dossiers
            and campaign.dossiers[d["commander"]].side == side)
    ][-DISPATCH_HISTORY_LIMIT:]

    # the player's converted railhead (supply flows freely over it); fall back
    # to the migration default for saves that predate the railhead system
    railhead = state.railheads.get(side)
    if railhead is None:
        railhead = sorted(
            default_railhead_on_load(
                state.game_map, state.control, side, state.supply_sources.get(side, [])
            )
        )

    # OKH objectives the player can currently see (issued, not yet closed;
    # provisional `met` objectives remain visible until their deadline passes)
    visible_objectives = [
        {**o, "turns_left": o["deadline_turn"] - state.turn}
        for o in state.objectives
        if o["status"] in ("active", "pending", "accepted")
        or (o["status"] == "met" and state.turn <= o["deadline_turn"])
    ]

    vp = {"axis": 0, "soviet": 0}
    for r in regions:
        vp[r["control"]] += r["victory_points"]

    return {
        "turn": state.turn,
        "date": state.date.isoformat(),
        "weather": state.weather,
        "player_side": side,
        "political_capital": campaign.political_capital,
        "victory_points": vp,
        "regions": regions,
        "edges": edges,
        "corps": own_corps,
        "contacts": visible_enemy_contacts(state, side),
        "railhead": railhead,
        "supply_legs": supply_legs(
            state.game_map, state.control, side,
            state.supply_sources.get(side, []), set(railhead),
        ),
        "commanders": player_commanders,
        "bench": bench,
        "directives": {
            k: v for k, v in state.directives.items() if k in own_commander_ids
        },
        "dispatches": dispatches,
        "conversations": {
            cid: thread
            for cid, thread in state.conversations.items()
            if cid in own_commander_ids
        },
        "last_report": _report_dict(session.last_report),
        "last_arrows": _last_arrows(state, session.last_report, side),
        "communiques": session.last_communiques,
        "objectives": visible_objectives,
        "victory": campaign.current_verdict(),
    }


@app.post("/api/game/new")
async def new_game():
    get_session().new_game()
    return snapshot(get_session())


@app.get("/api/game")
async def game_state():
    return snapshot(get_session())


@app.post("/api/game/directives")
async def set_directives(directives: dict[str, str]):
    session = get_session()
    campaign = session.require_campaign()
    own = set(campaign.active_commanders(campaign.player_side))
    unknown = set(directives) - own
    if unknown:
        raise HTTPException(400, f"not your commanders: {sorted(unknown)}")
    campaign.state.directives.update(directives)
    return {"ok": True}


@app.get("/api/game/progress")
async def turn_progress():
    session = get_session()
    return session.turn_progress or {"active": False}


@app.post("/api/game/end-turn")
async def end_turn():
    session = get_session()
    campaign = session.require_campaign()
    if campaign.current_verdict() is not None:
        raise HTTPException(409, "the campaign is over")
    own_ids = campaign.active_commanders(campaign.player_side)
    session.turn_progress = {
        "active": True,
        "phase": "orders",
        "commanders": [
            {
                "id": cid,
                "name": campaign.dossiers[cid].name,
                "role": campaign.dossiers[cid].role,
                "done": False,
            }
            for cid in own_ids
        ],
        "staff_done": False,
    }

    def on_progress(event: str, detail: str | None) -> None:
        prog = session.turn_progress
        if prog is None:
            return
        if event == "commander_done" and detail:
            for entry in prog["commanders"]:
                if entry["id"] == detail:
                    entry["done"] = True
                    break
        elif event in ("orders", "resolving", "staff", "communiques"):
            prog["phase"] = event
            if event == "communiques":
                prog["staff_done"] = True

    try:
        result = await campaign.play_turn({}, on_progress=on_progress)
    except LMStudioUnavailable as e:
        raise HTTPException(503, str(e)) from e
    finally:
        session.turn_progress = None
    session.last_report = result.report
    session.last_communiques = result.communiques
    campaign.save(session.save_path)
    return snapshot(session)


@app.post("/api/game/dismiss")
async def dismiss(body: dict):
    session = get_session()
    campaign = session.require_campaign()
    try:
        cost = campaign.dismiss(body["commander"], body["replacement"])
    except (ValueError, KeyError) as e:
        raise HTTPException(400, str(e)) from e
    campaign.save(session.save_path)
    return {
        "ok": True,
        "cost": cost,
        "political_capital": campaign.political_capital,
    }


@app.post("/api/game/converse")
async def converse(body: dict):
    session = get_session()
    campaign = session.require_campaign()
    try:
        reply = await campaign.converse(body["commander"], body["message"])
    except (ValueError, KeyError) as e:
        raise HTTPException(400, str(e)) from e
    except LMStudioUnavailable as e:
        raise HTTPException(503, str(e)) from e
    campaign.save(session.save_path)
    return {"reply": reply}


@app.post("/api/game/objective")
async def decide_objective(body: dict):
    session = get_session()
    campaign = session.require_campaign()
    try:
        result = campaign.decide_diversion(body["id"], bool(body["accept"]))
    except (ValueError, KeyError) as e:
        raise HTTPException(400, str(e)) from e
    campaign.save(session.save_path)
    return {**result, "political_capital": campaign.political_capital}


@app.get("/api/game/briefing/{commander}")
async def briefing(commander: str):
    session = get_session()
    campaign = session.require_campaign()
    if commander not in campaign.active_commanders(campaign.player_side):
        raise HTTPException(404, "not one of your active commanders")
    return {"briefing": build_briefing(campaign.state, commander)}


web_dir = ROOT / "web"
if web_dir.exists():
    app.mount("/", StaticFiles(directory=web_dir, html=True), name="web")
