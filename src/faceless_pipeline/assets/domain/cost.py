from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class CostBudget:
    cap_usd: float
    spent_usd: float = 0.0
    entries: list[dict] = field(default_factory=list)

    def can_spend(self, amount: float) -> bool:
        return self.spent_usd + amount <= self.cap_usd + 1e-9

    def record(self, *, provider: str, amount: float, detail: str) -> None:
        self.spent_usd += amount
        self.entries.append({"provider": provider, "amount_usd": round(amount, 4), "detail": detail})
