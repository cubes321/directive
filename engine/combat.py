"""Combat resolution: pure functions, no mutation.

``resolve_combat`` computes losses and retreat from force ratios plus a seeded
random swing; ``turn.py`` is responsible for applying the result to units.
"""

from __future__ import annotations

import random
from dataclasses import dataclass

from engine.units import Corps
from engine.weather import combat_factor

KIND_MULTIPLIER = {"panzer": 1.5, "motorized": 1.2, "infantry": 1.0}
TERRAIN_DEFENSE = {"urban": 1.5, "forest": 1.3, "marsh": 1.4, "river_line": 1.4, "clear": 1.0}
# Posture combat multipliers (baseline 1.0 = deliberate attack vs prepared
# defense, preserving the calibrated difficulty curve):
# - attack: deliberate assault (1.0x)
# - advance: march column hitting unexpected resistance (0.80x)
# - defend: prepared defense (1.0x)
# - reserve: stood down to rest/refit, vulnerable if attacked (0.75x)
# - caught moving (attack/advance when attacked in place): hasty defense (0.90x)
ATTACK_POSTURE_FACTOR = {
    "attack": 1.0,
    "advance": 0.80,
}
DEFEND_POSTURE_FACTOR = {
    "defend": 1.0,
    "reserve": 0.75,
    "attack": 0.90,
    "advance": 0.90,
}
RETREAT_THRESHOLD = 1.3
BASE_LOSS = 8
# Even a walkover costs the attacker something. Without this, lopsided odds put
# BASE_LOSS / effective below 0.5 and it rounded away to a free kill.
MIN_ATTACKER_LOSS = 1
# A corps out of supply is nearly combat-ineffective (was 0.30, which created a
# dead zone where supply 0 and 20 fought identically and let outrun spearheads
# win anyway). Lower floor = deep shortfalls bite; full supply is unaffected.
SUPPLY_FLOOR = 0.10
# Same reasoning for organization: a shattered corps is a poor obstacle, not a
# hole in the line. Without a floor, org 0 gave power exactly 0, the defence
# fell through to the max(defense, 1.0) guard, and "odds" became the attacker's
# raw power - 598:1 in one logged battle, with zero attacker losses.
ORG_FLOOR = 0.15


def _supply_factor(corps: Corps) -> float:
    return max(SUPPLY_FLOOR, corps.supply / 100)


def _org_factor(corps: Corps) -> float:
    return max(ORG_FLOOR, corps.organization / 100)


def _kind_multiplier(corps: Corps) -> float:
    """Mechanized shock is a fuel-dependent edge: the bonus above 1.0 fades with
    supply, so a panzer corps out of petrol fights closer to plain infantry."""
    return 1.0 + (KIND_MULTIPLIER[corps.kind] - 1.0) * _supply_factor(corps)


def _experience_factor(corps: Corps) -> float:
    return 0.75 + corps.experience / 200


def _posture_factor(posture: str | None, role: str = "attack") -> float:
    if posture is None:
        return 1.0
    table = ATTACK_POSTURE_FACTOR if role == "attack" else DEFEND_POSTURE_FACTOR
    return table.get(posture, 1.0)


@dataclass(frozen=True)
class CombatResult:
    odds: float  # attacker power / defender power, before random swing
    attacker_losses: int  # strength points, total across attacking corps
    defender_losses: int
    attacker_org_losses: int
    defender_org_losses: int
    defender_retreats: bool


def combat_power(corps: Corps, *, posture: str | None = None, role: str = "attack") -> float:
    return (
        corps.strength
        * _org_factor(corps)
        * _kind_multiplier(corps)
        * _supply_factor(corps)
        * _experience_factor(corps)
        * _posture_factor(posture, role)
    )


def power_breakdown(corps: Corps, *, posture: str | None = None, role: str = "attack") -> dict:
    """Every factor that went into ``combat_power`` for one corps, for battle
    telemetry: makes it explicit why a starved or worn corps hit as hard (or as
    softly) as it did. Kept in lockstep with ``combat_power`` above."""
    return {
        "id": corps.id,
        "side": corps.side,
        "commander": corps.commander,
        "kind": corps.kind,
        "strength": corps.strength,
        "organization": corps.organization,
        "supply": corps.supply,
        "posture": posture,
        "kind_multiplier": round(_kind_multiplier(corps), 3),
        "supply_factor": round(_supply_factor(corps), 3),
        "org_factor": round(_org_factor(corps), 3),
        "experience_factor": round(_experience_factor(corps), 3),
        "posture_factor": round(_posture_factor(posture, role), 3),
        "power": round(combat_power(corps, posture=posture, role=role), 1),
    }


def resolve_combat(
    attackers: list[Corps],
    defenders: list[Corps],
    terrain: str,
    rng: random.Random,
    weather: str = "clear",
    postures: dict[str, str] | None = None,
) -> CombatResult:
    postures = postures or {}
    attack = (
        sum(combat_power(c, posture=postures.get(c.id), role="attack") for c in attackers)
        * combat_factor(weather, attackers[0].side)
    )
    defense = (
        sum(combat_power(c, posture=postures.get(c.id), role="defend") for c in defenders)
        * TERRAIN_DEFENSE.get(terrain, 1.0)
        * combat_factor(weather, defenders[0].side)
    )
    odds = attack / max(defense, 1.0)
    effective = odds * rng.uniform(0.8, 1.2)

    attacker_losses = min(100, max(MIN_ATTACKER_LOSS, round(BASE_LOSS / max(effective, 0.4))))
    defender_losses = min(100, round(BASE_LOSS * effective))
    return CombatResult(
        odds=odds,
        attacker_losses=attacker_losses,
        defender_losses=defender_losses,
        attacker_org_losses=min(100, attacker_losses * 2),
        defender_org_losses=min(100, defender_losses * 2),
        defender_retreats=effective > RETREAT_THRESHOLD,
    )
