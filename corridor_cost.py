"""
Priced Across the Border
========================

A generalised-cost model for cross-border road freight on Southern African
(SADC) trade corridors.

The question this answers is a transport economics question, not an accounting
one: when a truck moves a load from Johannesburg to Lusaka, what does that
movement actually cost -- including the cost of the *time* the load spends
standing still at a border post, and the cost of the capital locked up inside
the trailer while it waits?

Operators quote line-haul. Line-haul is the part that is easy to see. This
model prices the parts that are not:

    total generalised cost = vehicle operating cost      (distance-driven)
                           + crew and standing cost      (time-driven)
                           + border transaction cost     (crossing-driven)
                           + in-transit inventory cost   (value x time)

The interesting output is not the total. It is the share of the total that a
shipper pays for delay rather than for distance, and how sharply that share
moves when border dwell changes. That number is what a corridor investment
case or a customs-reform argument is actually built on.

Usage
-----
    py corridor_cost.py                        # rank every corridor
    py corridor_cost.py --corridor Beira       # detail one corridor
    py corridor_cost.py --sensitivity          # elasticity table
    py corridor_cost.py --export results.csv   # write results to CSV

Author: Christiaan Ackermann
Standard library only -- no third-party dependencies.
"""

from __future__ import annotations

import argparse
import csv
import sys
from dataclasses import dataclass
from pathlib import Path

DATA_DIR = Path(__file__).parent / "data"
HOURS_PER_YEAR = 365 * 24


# ---------------------------------------------------------------------------
# Inputs
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Corridor:
    """One origin-destination road corridor and its physical characteristics."""

    corridor: str
    origin: str
    destination: str
    distance_km: float
    border_posts: int
    border_dwell_hours: float
    avg_speed_kph: float
    toll_cost_per_km: float
    road_roughness_factor: float

    @property
    def label(self) -> str:
        return f"{self.origin} -> {self.destination}"


@dataclass(frozen=True)
class Assumptions:
    """Operating cost and cargo assumptions shared across all corridors."""

    fuel_price_per_litre: float
    fuel_burn_litres_per_100km: float
    maintenance_cost_per_km: float
    driver_cost_per_hour: float
    vehicle_fixed_cost_per_day: float
    clearing_fee_per_border: float
    demurrage_free_hours: float
    demurrage_cost_per_hour: float
    driving_hours_per_day: float
    rest_hours_per_break: float
    payload_tonnes: float
    cargo_value_per_tonne: float
    inventory_carrying_rate: float

    def replace(self, **changes: float) -> "Assumptions":
        """Return a copy with some parameters overridden (for sensitivity runs)."""
        current = vars(self).copy()
        for key, value in changes.items():
            if key not in current:
                raise KeyError(f"unknown assumption: {key}")
            current[key] = value
        return Assumptions(**current)


# ---------------------------------------------------------------------------
# Outputs
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CostResult:
    """The costed outcome of running one corridor under one set of assumptions."""

    corridor: Corridor
    driving_hours: float
    rest_hours: float
    border_hours: float
    fuel_cost: float
    maintenance_cost: float
    toll_cost: float
    crew_cost: float
    standing_cost: float
    clearing_cost: float
    demurrage_cost: float
    inventory_cost: float

    @property
    def transit_hours(self) -> float:
        return self.driving_hours + self.rest_hours + self.border_hours

    @property
    def transit_days(self) -> float:
        return self.transit_hours / 24.0

    @property
    def distance_cost(self) -> float:
        """Costs that scale with kilometres travelled."""
        return self.fuel_cost + self.maintenance_cost + self.toll_cost

    @property
    def time_cost(self) -> float:
        """Costs that scale with hours elapsed, wherever the truck is."""
        return self.crew_cost + self.standing_cost

    @property
    def border_cost(self) -> float:
        """Costs incurred only because a frontier exists."""
        return self.clearing_cost + self.demurrage_cost

    @property
    def total_cost(self) -> float:
        return (
            self.distance_cost + self.time_cost + self.border_cost + self.inventory_cost
        )

    def cost_per_tonne(self, payload_tonnes: float) -> float:
        return self.total_cost / payload_tonnes

    def cost_per_tonne_km(self, payload_tonnes: float) -> float:
        return self.total_cost / (payload_tonnes * self.corridor.distance_km)

    @property
    def delay_cost(self) -> float:
        """
        What the shipper pays for standing still.

        Border transaction costs, plus the crew, standing and inventory costs
        accrued during border dwell. This is the number a customs-reform or
        one-stop-border-post business case has to beat.
        """
        if not self.transit_hours:
            return self.border_cost
        dwell_share = self.border_hours / self.transit_hours
        return self.border_cost + dwell_share * (self.time_cost + self.inventory_cost)

    @property
    def delay_share(self) -> float:
        return self.delay_cost / self.total_cost if self.total_cost else 0.0


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------


def load_corridors(path: Path) -> list[Corridor]:
    """Read the corridor table, coercing each column to its proper type."""
    corridors: list[Corridor] = []
    with path.open(newline="", encoding="utf-8") as handle:
        for line_no, row in enumerate(csv.DictReader(handle), start=2):
            try:
                corridors.append(
                    Corridor(
                        corridor=row["corridor"].strip(),
                        origin=row["origin"].strip(),
                        destination=row["destination"].strip(),
                        distance_km=float(row["distance_km"]),
                        border_posts=int(row["border_posts"]),
                        border_dwell_hours=float(row["border_dwell_hours"]),
                        avg_speed_kph=float(row["avg_speed_kph"]),
                        toll_cost_per_km=float(row["toll_cost_per_km"]),
                        road_roughness_factor=float(row["road_roughness_factor"]),
                    )
                )
            except (KeyError, ValueError) as exc:
                raise ValueError(f"{path.name} line {line_no}: {exc}") from exc
    if not corridors:
        raise ValueError(f"{path.name} contains no corridors")
    return corridors


def load_assumptions(path: Path) -> Assumptions:
    """Read the long-form parameter table into a single Assumptions record."""
    values: dict[str, float] = {}
    with path.open(newline="", encoding="utf-8") as handle:
        for line_no, row in enumerate(csv.DictReader(handle), start=2):
            name = row["parameter"].strip()
            try:
                values[name] = float(row["value"])
            except ValueError as exc:
                raise ValueError(f"{path.name} line {line_no}: {exc}") from exc

    expected = set(Assumptions.__annotations__)
    missing = expected - set(values)
    if missing:
        raise ValueError(f"{path.name} is missing: {', '.join(sorted(missing))}")

    return Assumptions(**{name: values[name] for name in expected})


# ---------------------------------------------------------------------------
# The model
# ---------------------------------------------------------------------------


def mandatory_rest_hours(driving_hours: float, a: Assumptions) -> float:
    """
    Rest the trip forces on the operator.

    A driver may work driving_hours_per_day before a mandatory break. A trip of
    twenty hours' driving therefore carries two full rest periods, not two and
    a fraction -- the truck is either stopped or it is not.
    """
    if a.driving_hours_per_day <= 0:
        raise ValueError("driving_hours_per_day must be positive")
    full_shifts = int(driving_hours // a.driving_hours_per_day)
    return full_shifts * a.rest_hours_per_break


def cost_corridor(c: Corridor, a: Assumptions) -> CostResult:
    """Price one corridor end to end under one set of assumptions."""
    if c.avg_speed_kph <= 0:
        raise ValueError(f"{c.label}: avg_speed_kph must be positive")

    driving_hours = c.distance_km / c.avg_speed_kph
    rest_hours = mandatory_rest_hours(driving_hours, a)
    border_hours = c.border_dwell_hours

    # Distance-driven costs. Rough road surfaces raise fuel burn and wear, so
    # the roughness factor is applied to both, but not to tolls.
    litres = (c.distance_km / 100.0) * a.fuel_burn_litres_per_100km
    fuel_cost = litres * a.fuel_price_per_litre * c.road_roughness_factor
    maintenance_cost = (
        c.distance_km * a.maintenance_cost_per_km * c.road_roughness_factor
    )
    toll_cost = c.distance_km * c.toll_cost_per_km

    # Time-driven costs. These accrue whether the truck is moving or queueing,
    # which is precisely why border dwell is expensive.
    transit_hours = driving_hours + rest_hours + border_hours
    crew_cost = transit_hours * a.driver_cost_per_hour
    standing_cost = (transit_hours / 24.0) * a.vehicle_fixed_cost_per_day

    # Crossing-driven costs.
    clearing_cost = c.border_posts * a.clearing_fee_per_border
    free_time = c.border_posts * a.demurrage_free_hours
    chargeable_dwell = max(0.0, border_hours - free_time)
    demurrage_cost = chargeable_dwell * a.demurrage_cost_per_hour

    # The shipper's cost of capital sitting inside the trailer.
    cargo_value = a.payload_tonnes * a.cargo_value_per_tonne
    inventory_cost = (
        cargo_value * a.inventory_carrying_rate * (transit_hours / HOURS_PER_YEAR)
    )

    return CostResult(
        corridor=c,
        driving_hours=driving_hours,
        rest_hours=rest_hours,
        border_hours=border_hours,
        fuel_cost=fuel_cost,
        maintenance_cost=maintenance_cost,
        toll_cost=toll_cost,
        crew_cost=crew_cost,
        standing_cost=standing_cost,
        clearing_cost=clearing_cost,
        demurrage_cost=demurrage_cost,
        inventory_cost=inventory_cost,
    )


def elasticity(baseline: float, shocked: float, shock_fraction: float) -> float:
    """
    Arc elasticity of total cost with respect to one input.

    Reads as: a 1% rise in the input moves total cost by this many percent.
    """
    if baseline == 0 or shock_fraction == 0:
        return 0.0
    return ((shocked - baseline) / baseline) / shock_fraction


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------


def rand(amount: float) -> str:
    return f"R{amount:>12,.0f}"


def print_ranking(results: list[CostResult], a: Assumptions) -> None:
    print()
    print(
        "CORRIDOR COST RANKING  (per fully laden trip, "
        f"{a.payload_tonnes:.0f}t payload)"
    )
    print("=" * 104)
    print(
        f"{'Corridor':<16}{'Route':<34}{'Days':>6}{'Total':>14}"
        f"{'R/tonne':>11}{'R/t-km':>9}{'Delay %':>10}"
    )
    print("-" * 104)

    for r in sorted(results, key=lambda x: x.cost_per_tonne_km(a.payload_tonnes)):
        print(
            f"{r.corridor.corridor:<16}"
            f"{r.corridor.label:<34}"
            f"{r.transit_days:>6.1f}"
            f"{r.total_cost:>14,.0f}"
            f"{r.cost_per_tonne(a.payload_tonnes):>11,.0f}"
            f"{r.cost_per_tonne_km(a.payload_tonnes):>9.2f}"
            f"{r.delay_share:>9.0%}"
        )

    print("-" * 104)
    worst = max(results, key=lambda x: x.delay_share)
    best = min(results, key=lambda x: x.delay_share)
    print(
        f"Delay cost ranges from {best.delay_share:.0%} of total on "
        f"{best.corridor.label} to {worst.delay_share:.0%} on {worst.corridor.label}."
    )
    print(
        f"On {worst.corridor.label} that is {rand(worst.delay_cost).strip()} per trip "
        "paid for standing still."
    )
    print()


def print_detail(r: CostResult, a: Assumptions) -> None:
    c = r.corridor
    print()
    print(f"{c.corridor.upper()} CORRIDOR  --  {c.label}")
    print("=" * 62)
    print(f"  Distance          {c.distance_km:>10,.0f} km")
    print(f"  Border posts      {c.border_posts:>10d}")
    print(f"  Driving           {r.driving_hours:>10.1f} h")
    print(f"  Mandatory rest    {r.rest_hours:>10.1f} h")
    print(f"  Border dwell      {r.border_hours:>10.1f} h")
    print(f"  Total transit     {r.transit_days:>10.1f} days")
    print()
    print("  COST BUILD-UP")
    print("  " + "-" * 58)

    lines = [
        ("Fuel", r.fuel_cost),
        ("Maintenance and tyres", r.maintenance_cost),
        ("Tolls", r.toll_cost),
        ("Crew", r.crew_cost),
        ("Vehicle standing cost", r.standing_cost),
        ("Customs clearing", r.clearing_cost),
        ("Border demurrage", r.demurrage_cost),
        ("Inventory in transit", r.inventory_cost),
    ]
    for name, value in lines:
        share = value / r.total_cost if r.total_cost else 0.0
        bar = "#" * int(round(share * 30))
        print(f"  {name:<24}{rand(value)}  {share:>5.1%}  {bar}")

    print("  " + "-" * 58)
    print(f"  {'TOTAL':<24}{rand(r.total_cost)}")
    print()
    print(f"  Cost per tonne          {rand(r.cost_per_tonne(a.payload_tonnes))}")
    print(f"  Cost per tonne-km       R{r.cost_per_tonne_km(a.payload_tonnes):>11.2f}")
    print(
        f"  Cost of delay           {rand(r.delay_cost)}  "
        f"({r.delay_share:.0%} of total)"
    )
    print()


def print_sensitivity(corridors: list[Corridor], a: Assumptions) -> None:
    """
    How hard does each corridor's cost react to the things that actually move?

    Fuel price is the shock operators talk about. Border dwell is the one they
    absorb silently. Comparing the two elasticities side by side is the whole
    argument for corridor facilitation over fuel hedging.
    """
    shock = 0.20
    print()
    print(f"SENSITIVITY  --  elasticity of total cost to a +{shock:.0%} shock")
    print("=" * 88)
    print(f"{'Route':<34}{'Fuel price':>14}{'Border dwell':>16}{'Cargo value':>15}")
    print("-" * 88)

    for c in corridors:
        base = cost_corridor(c, a).total_cost

        fuel = cost_corridor(
            c, a.replace(fuel_price_per_litre=a.fuel_price_per_litre * (1 + shock))
        ).total_cost

        longer_dwell = Corridor(
            **{**vars(c), "border_dwell_hours": c.border_dwell_hours * (1 + shock)}
        )
        dwell = cost_corridor(longer_dwell, a).total_cost

        cargo = cost_corridor(
            c, a.replace(cargo_value_per_tonne=a.cargo_value_per_tonne * (1 + shock))
        ).total_cost

        print(
            f"{c.label:<34}"
            f"{elasticity(base, fuel, shock):>14.3f}"
            f"{elasticity(base, dwell, shock):>16.3f}"
            f"{elasticity(base, cargo, shock):>15.3f}"
        )

    print("-" * 88)
    print("Read as: a 1% rise in the input raises total trip cost by this many percent.")
    print()


def export_csv(results: list[CostResult], a: Assumptions, path: Path) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                "corridor", "origin", "destination", "distance_km", "border_posts",
                "transit_days", "fuel", "maintenance", "tolls", "crew", "standing",
                "clearing", "demurrage", "inventory", "total_cost",
                "cost_per_tonne", "cost_per_tonne_km", "delay_cost", "delay_share",
            ]
        )
        for r in results:
            c = r.corridor
            writer.writerow(
                [
                    c.corridor, c.origin, c.destination, c.distance_km, c.border_posts,
                    round(r.transit_days, 2), round(r.fuel_cost, 2),
                    round(r.maintenance_cost, 2), round(r.toll_cost, 2),
                    round(r.crew_cost, 2), round(r.standing_cost, 2),
                    round(r.clearing_cost, 2), round(r.demurrage_cost, 2),
                    round(r.inventory_cost, 2), round(r.total_cost, 2),
                    round(r.cost_per_tonne(a.payload_tonnes), 2),
                    round(r.cost_per_tonne_km(a.payload_tonnes), 4),
                    round(r.delay_cost, 2), round(r.delay_share, 4),
                ]
            )
    print(f"Wrote {len(results)} corridors to {path}")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generalised cost model for SADC cross-border road freight."
    )
    parser.add_argument("--corridor", help="show a detailed build-up for one corridor")
    parser.add_argument(
        "--sensitivity", action="store_true", help="show the elasticity table"
    )
    parser.add_argument("--export", type=Path, help="write full results to a CSV file")
    parser.add_argument(
        "--corridors-file", type=Path, default=DATA_DIR / "corridors.csv"
    )
    parser.add_argument(
        "--assumptions-file", type=Path, default=DATA_DIR / "cost_assumptions.csv"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    try:
        corridors = load_corridors(args.corridors_file)
        assumptions = load_assumptions(args.assumptions_file)
    except (OSError, ValueError) as exc:
        print(f"Could not load inputs: {exc}", file=sys.stderr)
        return 1

    results = [cost_corridor(c, assumptions) for c in corridors]

    if args.corridor:
        needle = args.corridor.lower()
        matches = [
            r
            for r in results
            if needle in r.corridor.corridor.lower()
            or needle in r.corridor.label.lower()
        ]
        if not matches:
            print(f"No corridor matching {args.corridor!r}.", file=sys.stderr)
            names = sorted({c.corridor for c in corridors})
            print("Available: " + ", ".join(names), file=sys.stderr)
            return 1
        for r in matches:
            print_detail(r, assumptions)
    else:
        print_ranking(results, assumptions)

    if args.sensitivity:
        print_sensitivity(corridors, assumptions)

    if args.export:
        export_csv(results, assumptions, args.export)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
