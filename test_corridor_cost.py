"""
Tests for the corridor cost model.

Run with:  py test_corridor_cost.py

No test framework required -- plain asserts, so it runs on any Python install.
Each test states the economic property it is defending, not just the number,
because the number will change every time the assumptions file is updated and
the property should not.
"""

from pathlib import Path

from corridor_cost import (
    Assumptions,
    Corridor,
    cost_corridor,
    elasticity,
    load_assumptions,
    load_corridors,
    mandatory_rest_hours,
)

DATA_DIR = Path(__file__).parent / "data"


def sample_assumptions() -> Assumptions:
    """A deliberately round set of numbers so the arithmetic is checkable by hand."""
    return Assumptions(
        fuel_price_per_litre=20.0,
        fuel_burn_litres_per_100km=40.0,
        maintenance_cost_per_km=4.0,
        driver_cost_per_hour=100.0,
        vehicle_fixed_cost_per_day=2400.0,
        clearing_fee_per_border=2000.0,
        demurrage_free_hours=8.0,
        demurrage_cost_per_hour=100.0,
        driving_hours_per_day=10.0,
        rest_hours_per_break=10.0,
        payload_tonnes=25.0,
        cargo_value_per_tonne=40000.0,
        inventory_carrying_rate=0.20,
    )


def sample_corridor(**overrides) -> Corridor:
    base = dict(
        corridor="Test",
        origin="A",
        destination="B",
        distance_km=1000.0,
        border_posts=1,
        border_dwell_hours=10.0,
        avg_speed_kph=50.0,
        toll_cost_per_km=0.50,
        road_roughness_factor=1.0,
    )
    base.update(overrides)
    return Corridor(**base)


def test_distance_costs_are_arithmetic() -> None:
    """1000 km at 40 l/100km and R20/l is 400 litres, so R8,000 of fuel."""
    r = cost_corridor(sample_corridor(), sample_assumptions())
    assert abs(r.fuel_cost - 8000.0) < 1e-6, r.fuel_cost
    assert abs(r.maintenance_cost - 4000.0) < 1e-6, r.maintenance_cost
    assert abs(r.toll_cost - 500.0) < 1e-6, r.toll_cost


def test_rest_is_granted_in_whole_periods() -> None:
    """
    A truck is either stopped or it is not.

    20 hours of driving at a 10-hour limit is two completed shifts, so two full
    rest periods. 19 hours is one. Rounding this to a fraction would quietly
    understate transit time on every long corridor.
    """
    a = sample_assumptions()
    assert mandatory_rest_hours(20.0, a) == 20.0
    assert mandatory_rest_hours(19.0, a) == 10.0
    assert mandatory_rest_hours(9.0, a) == 0.0


def test_roughness_raises_running_costs_but_not_tolls() -> None:
    """A bad road surface costs fuel and tyres. The toll gate charges the same."""
    a = sample_assumptions()
    smooth = cost_corridor(sample_corridor(road_roughness_factor=1.0), a)
    rough = cost_corridor(sample_corridor(road_roughness_factor=1.2), a)

    assert rough.fuel_cost > smooth.fuel_cost
    assert rough.maintenance_cost > smooth.maintenance_cost
    assert abs(rough.toll_cost - smooth.toll_cost) < 1e-6


def test_demurrage_only_bites_after_free_time() -> None:
    """Free time is per border post, so two posts carry twice the free hours."""
    a = sample_assumptions()

    within = cost_corridor(sample_corridor(border_dwell_hours=8.0), a)
    assert within.demurrage_cost == 0.0

    over = cost_corridor(sample_corridor(border_dwell_hours=12.0), a)
    assert abs(over.demurrage_cost - 400.0) < 1e-6, over.demurrage_cost

    two_posts = cost_corridor(
        sample_corridor(border_posts=2, border_dwell_hours=12.0), a
    )
    assert two_posts.demurrage_cost == 0.0


def test_dwell_raises_total_cost_through_several_channels() -> None:
    """
    Standing at a border is not free even inside free time.

    The crew is still paid, the vehicle is still financed, and the cargo is
    still capital. A model that only charged demurrage would price a one-stop
    border post at close to zero benefit, which is the exact mistake this
    model exists to avoid.
    """
    a = sample_assumptions()
    quick = cost_corridor(sample_corridor(border_dwell_hours=2.0), a)
    slow = cost_corridor(sample_corridor(border_dwell_hours=6.0), a)

    assert slow.demurrage_cost == quick.demurrage_cost == 0.0
    assert slow.crew_cost > quick.crew_cost
    assert slow.standing_cost > quick.standing_cost
    assert slow.inventory_cost > quick.inventory_cost
    assert slow.total_cost > quick.total_cost


def test_components_sum_to_total() -> None:
    """No cost may be counted twice, and none may go missing."""
    r = cost_corridor(sample_corridor(), sample_assumptions())
    parts = (
        r.fuel_cost
        + r.maintenance_cost
        + r.toll_cost
        + r.crew_cost
        + r.standing_cost
        + r.clearing_cost
        + r.demurrage_cost
        + r.inventory_cost
    )
    assert abs(parts - r.total_cost) < 1e-9


def test_delay_cost_is_bounded_by_total() -> None:
    """A share is a share. It cannot exceed the thing it is a share of."""
    a = sample_assumptions()
    for dwell in (0.0, 5.0, 20.0, 60.0):
        r = cost_corridor(sample_corridor(border_dwell_hours=dwell), a)
        assert 0.0 <= r.delay_share <= 1.0, (dwell, r.delay_share)
    zero = cost_corridor(sample_corridor(border_posts=0, border_dwell_hours=0.0), a)
    assert zero.delay_cost == 0.0


def test_dwell_elasticity_beats_fuel_on_a_bad_border() -> None:
    """
    The finding the model exists to produce.

    On a corridor with a long frontier queue, total trip cost responds more to
    border dwell than to the diesel price. On a corridor with a quick crossing
    it does not. If this ever inverts, the model has lost the plot.
    """
    a = sample_assumptions()
    shock = 0.20

    def elasticities(dwell_hours: float) -> tuple[float, float]:
        c = sample_corridor(border_dwell_hours=dwell_hours)
        base = cost_corridor(c, a).total_cost
        fuel = cost_corridor(
            c, a.replace(fuel_price_per_litre=a.fuel_price_per_litre * (1 + shock))
        ).total_cost
        longer = sample_corridor(border_dwell_hours=dwell_hours * (1 + shock))
        dwell = cost_corridor(longer, a).total_cost
        return elasticity(base, fuel, shock), elasticity(base, dwell, shock)

    fuel_bad, dwell_bad = elasticities(40.0)
    assert dwell_bad > fuel_bad, (fuel_bad, dwell_bad)

    fuel_good, dwell_good = elasticities(3.0)
    assert dwell_good < fuel_good, (fuel_good, dwell_good)


def test_shipped_data_files_load_and_cost() -> None:
    """The data that ships with the repo must actually run."""
    corridors = load_corridors(DATA_DIR / "corridors.csv")
    assumptions = load_assumptions(DATA_DIR / "cost_assumptions.csv")

    assert len(corridors) >= 5
    for c in corridors:
        r = cost_corridor(c, assumptions)
        assert r.total_cost > 0
        assert r.transit_days > 0
        assert 0.0 <= r.delay_share <= 1.0


def test_replace_rejects_unknown_parameters() -> None:
    """A typo in an assumption name should fail loudly, not silently do nothing."""
    a = sample_assumptions()
    try:
        a.replace(fuel_price_per_liter=99.0)  # American spelling, wrong key
    except KeyError:
        pass
    else:
        raise AssertionError("replace() accepted an unknown parameter")


def main() -> int:
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failures = 0
    for test in tests:
        try:
            test()
        except AssertionError as exc:
            failures += 1
            print(f"FAIL  {test.__name__}: {exc}")
        except Exception as exc:  # noqa: BLE001 - surface anything unexpected
            failures += 1
            print(f"ERROR {test.__name__}: {type(exc).__name__}: {exc}")
        else:
            print(f"pass  {test.__name__}")

    print()
    print(f"{len(tests) - failures}/{len(tests)} passed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
