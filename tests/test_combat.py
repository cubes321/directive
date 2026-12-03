import random

from engine.combat import RETREAT_THRESHOLD, combat_power, power_breakdown, resolve_combat
from engine.units import Corps


def make_corps(**overrides):
    base = dict(id="c1", name="C1", side="axis", kind="infantry", location="x", commander="cmd")
    base.update(overrides)
    return Corps(**base)


def rng(seed=42):
    return random.Random(seed)


def test_panzer_outpowers_infantry_at_equal_stats():
    assert combat_power(make_corps(kind="panzer")) > combat_power(make_corps(kind="infantry"))


def test_low_supply_degrades_power():
    assert combat_power(make_corps(supply=10)) < combat_power(make_corps(supply=100))


def test_disorganized_corps_fights_poorly():
    assert combat_power(make_corps(organization=20)) < combat_power(make_corps(organization=100))


def test_no_supply_dead_zone_between_low_values():
    # The old max(0.30, ...) floor made supply 0 and 20 fight identically. Now a
    # deeper supply shortfall is a deeper penalty.
    assert combat_power(make_corps(supply=20)) > combat_power(make_corps(supply=0))
    assert combat_power(make_corps(supply=25)) > combat_power(make_corps(supply=15))


def test_panzer_shock_bonus_fades_without_fuel():
    full = power_breakdown(make_corps(kind="panzer", supply=100))
    starved = power_breakdown(make_corps(kind="panzer", supply=25))
    assert full["kind_multiplier"] == 1.5           # full fuel: full shock bonus
    assert starved["kind_multiplier"] < 1.5         # out of fuel: bonus fades


def test_well_supplied_blitz_is_unchanged():
    # regression: at full supply a panzer still out-hits infantry by exactly 1.5x
    p = combat_power(make_corps(kind="panzer", supply=100))
    i = combat_power(make_corps(kind="infantry", supply=100))
    assert abs(p - 1.5 * i) < 1e-9


def test_massed_panzers_no_longer_auto_win_when_outrun():
    defender = [make_corps(id="d", side="soviet", strength=90, organization=60)]
    outrun = [make_corps(id=f"a{i}", kind="panzer", supply=20) for i in range(3)]
    supplied = [make_corps(id=f"b{i}", kind="panzer", supply=100) for i in range(3)]
    # odds is the pre-swing ratio, so this is deterministic
    assert resolve_combat(outrun, defender, terrain="clear", rng=rng()).odds < RETREAT_THRESHOLD
    assert resolve_combat(supplied, defender, terrain="clear", rng=rng()).odds > RETREAT_THRESHOLD


def test_shattered_corps_still_offers_some_resistance():
    # Organization used to multiply straight through, so org 0 meant power
    # EXACTLY 0: the defence collapsed to the max(defense, 1.0) guard and odds
    # became the attacker's raw power (a real game logged 598:1, zero attacker
    # losses). Broken men still shoot; give organization the same floor supply has.
    assert combat_power(make_corps(organization=0)) > 0
    assert combat_power(make_corps(organization=0)) < combat_power(make_corps(organization=50))


def test_odds_against_a_broken_defender_are_a_real_ratio():
    attackers = [make_corps(id=f"a{i}", kind="panzer") for i in range(4)]
    broken = [make_corps(id="d1", side="soviet", strength=30, organization=0)]
    result = resolve_combat(attackers, broken, terrain="clear", rng=rng())
    assert result.defender_retreats          # still a rout, as it should be
    # When the defence collapsed to zero, odds became the attacker's raw power
    # divided by the max(defense, 1.0) guard. A real ratio must be smaller.
    assert result.odds < sum(combat_power(a) for a in attackers)
    assert result.attacker_losses > 0        # and no assault is ever entirely free


def test_overwhelming_attack_forces_retreat():
    attackers = [make_corps(id=f"a{i}", kind="panzer") for i in range(3)]
    defenders = [make_corps(id="d1", side="soviet", strength=40, organization=40)]
    result = resolve_combat(attackers, defenders, terrain="clear", rng=rng())
    assert result.defender_retreats
    assert result.defender_losses > result.attacker_losses


def test_even_fight_defender_holds():
    attackers = [make_corps(id="a1")]
    defenders = [make_corps(id="d1", side="soviet")]
    result = resolve_combat(attackers, defenders, terrain="clear", rng=rng())
    assert not result.defender_retreats


def test_urban_terrain_helps_defender():
    attackers = [make_corps(id=f"a{i}", kind="panzer") for i in range(2)]
    defenders = [make_corps(id="d1", side="soviet", strength=60, organization=60)]
    clear = resolve_combat(attackers, defenders, terrain="clear", rng=rng())
    urban = resolve_combat(attackers, defenders, terrain="urban", rng=rng())
    assert clear.odds > urban.odds


def test_same_seed_same_result():
    attackers = [make_corps(id="a1", kind="panzer")]
    defenders = [make_corps(id="d1", side="soviet")]
    r1 = resolve_combat(attackers, defenders, terrain="clear", rng=rng(7))
    r2 = resolve_combat(attackers, defenders, terrain="clear", rng=rng(7))
    assert (r1.attacker_losses, r1.defender_losses, r1.defender_retreats) == (
        r2.attacker_losses,
        r2.defender_losses,
        r2.defender_retreats,
    )


def test_combat_does_not_mutate_units():
    attackers = [make_corps(id="a1", kind="panzer")]
    defenders = [make_corps(id="d1", side="soviet")]
    before = (attackers[0].strength, defenders[0].strength)
    resolve_combat(attackers, defenders, terrain="clear", rng=rng())
    assert (attackers[0].strength, defenders[0].strength) == before


def test_attack_outperforms_advance_against_unexpected_resistance():
    attackers = [make_corps(id="a1", kind="panzer")]
    defenders = [make_corps(id="d1", side="soviet")]
    deliberate = resolve_combat(
        attackers, defenders, terrain="clear", rng=rng(), postures={"a1": "attack", "d1": "defend"}
    )
    march = resolve_combat(
        attackers, defenders, terrain="clear", rng=rng(), postures={"a1": "advance", "d1": "defend"}
    )
    assert deliberate.odds > march.odds
    assert abs(deliberate.odds / march.odds - 1.25) < 1e-9


def test_defend_outperforms_reserve_and_caught_moving_when_attacked():
    attackers = [make_corps(id="a1", kind="panzer")]
    defenders = [make_corps(id="d1", side="soviet")]
    dug_in = resolve_combat(
        attackers, defenders, terrain="clear", rng=rng(), postures={"a1": "attack", "d1": "defend"}
    )
    moving = resolve_combat(
        attackers, defenders, terrain="clear", rng=rng(), postures={"a1": "attack", "d1": "advance"}
    )
    resting = resolve_combat(
        attackers, defenders, terrain="clear", rng=rng(), postures={"a1": "attack", "d1": "reserve"}
    )
    assert dug_in.odds < moving.odds < resting.odds


def test_power_breakdown_reflects_posture_factor():
    c = make_corps(id="d1", side="soviet")
    b = power_breakdown(c, posture="reserve", role="defend")
    assert b["posture"] == "reserve"
    assert abs(b["posture_factor"] - 0.75) < 1e-9
    assert abs(b["power"] - round(combat_power(c, posture="reserve", role="defend"), 1)) < 1e-9
