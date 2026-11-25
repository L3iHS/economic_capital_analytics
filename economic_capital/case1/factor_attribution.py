"""Exact main and joint effects for a two-date dNPV comparison."""
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP, localcontext

FACTORS = ("time", "cashflows", "curves")
STATE_COUNT = 1 << len(FACTORS)


@dataclass
class ScenarioAttribution:
    """Unrounded scenario PV of common IDs at each combination of factor states."""
    states: list[Decimal] = field(default_factory=lambda: [Decimal(0)] * STATE_COUNT)
    settled_payments: Decimal = Decimal(0)
    entries: Decimal = Decimal(0)
    exits: Decimal = Decimal(0)

    def add(self, other: "ScenarioAttribution") -> None:
        for index, value in enumerate(other.states):
            self.states[index] += value
        self.settled_payments += other.settled_payments
        self.entries += other.entries
        self.exits += other.exits

    def against(self, base: "ScenarioAttribution", change: dict[str, str], *,
                stress_pv: dict[str, Decimal], base_pv: dict[str, Decimal]) -> dict:
        with localcontext() as context:
            context.prec = 50
            # Inclusion-exclusion on the three binary factors. Each term
            # is the part of that combination not explained by its subsets.
            effects = [stress - baseline for stress, baseline in zip(self.states, base.states)]
            for index in range(len(FACTORS)):
                bit = 1 << index
                for mask in range(STATE_COUNT):
                    if mask & bit:
                        effects[mask] -= effects[mask ^ bit]

            factors = {
                "settled_payments": self.settled_payments - base.settled_payments,
                **{factor: effects[1 << index] for index, factor in enumerate(FACTORS)},
                "entries": self.entries - base.entries,
                "exits": self.exits - base.exits,
            }
            delta = (stress_pv["pv_after"] - base_pv["pv_after"]
                     - (stress_pv["pv_before"] - base_pv["pv_before"]))
            joint = {mask: effects[mask] for mask in range(STATE_COUNT) if mask.bit_count() > 1}
            if abs(sum(factors.values()) + sum(joint.values()) - delta) > Decimal("0.00000001"):
                raise ArithmeticError("Factor contributions do not match the unrounded dNPV change")
            interactions = [
                {
                    "factors": [factor for index, factor in enumerate(FACTORS) if mask & (1 << index)],
                    "contribution": _round_money(value),
                }
                for mask, value in joint.items()
            ]
            rounded_factors = {name: _round_money(value) for name, value in factors.items()}
            explained = sum(Decimal(value) for value in rounded_factors.values())
            explained += sum(Decimal(item["contribution"]) for item in interactions)
            shapley = dict(factors)
            for mask, value in joint.items():
                for index, factor in enumerate(FACTORS):
                    if mask & (1 << index):
                        shapley[factor] += value / mask.bit_count()
            rounded_shapley = {name: _round_money(value) for name, value in shapley.items()}
            return {
                **change,
                "factors": rounded_factors,
                "interactions": interactions,
                "rounding_adjustment": _round_money(Decimal(change["delta"]) - explained),
                "shapley": rounded_shapley,
                "shapley_rounding_adjustment": _round_money(
                    Decimal(change["delta"]) - sum(map(Decimal, rounded_shapley.values()))
                ),
            }


def dnpv_change(base: dict[str, str], stress: dict[str, str]) -> dict[str, str]:
    before = Decimal(stress["pv_before"]) - Decimal(base["pv_before"])
    after = Decimal(stress["pv_after"]) - Decimal(base["pv_after"])
    return {"before": str(before), "after": str(after), "delta": str(after - before)}


def _round_money(value: Decimal) -> str:
    return str((value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) + Decimal("0.00")))
