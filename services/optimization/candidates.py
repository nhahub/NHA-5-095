"""Randomized candidate generation (Python, seeded) and the global training budget."""
from __future__ import annotations

import random
from math import prod
from typing import Any

from core.contracts.optimization import Candidate, OptimizationPlan, config_hash
from core.contracts.schemas import ExecutionPlan
from services.optimization.validator import _key


class BudgetExceeded(RuntimeError):
    pass


class OptimizationBudget:
    """ONE budget per Experiment per optimization round (not per model)."""

    def __init__(self, max_trainings: int):
        if max_trainings < 0:
            raise ValueError("max_trainings cannot be negative.")
        self.max_trainings, self.used = max_trainings, 0

    @property
    def remaining(self) -> int:
        return self.max_trainings - self.used

    def consume(self, n: int = 1) -> None:
        if self.used + n > self.max_trainings:
            raise BudgetExceeded(f"Optimization budget of {self.max_trainings} trainings would be exceeded.")
        self.used += n


def _decode(index: int, params: list[str], space: dict[str, list[Any]]) -> dict[str, Any]:
    out = {}
    for name in reversed(params):
        values = space[name]
        index, r = divmod(index, len(values))
        out[name] = values[r]
    return {name: out[name] for name in params}


def _baseline_index(params, space, baseline_hp) -> int | None:
    idx = 0
    for name in params:
        values = space[name]
        keys = [_key(v) for v in values]
        k = _key(baseline_hp.get(name))
        if k not in keys:
            return None
        idx = idx * len(values) + keys.index(k)
    return idx


def allocate_budget(capacity: dict[str, int], priority_order: list[str], budget: int) -> dict[str, int]:
    """First 1 training per model in priority order, then surplus goes to the highest priorities.
    Models beyond the budget get 0 -> not every model must be optimized."""
    alloc = {m: 0 for m in priority_order}
    remaining = budget
    for m in priority_order:
        if remaining and capacity[m] > 0:
            alloc[m] += 1
            remaining -= 1
    for m in priority_order:
        while remaining and alloc[m] and alloc[m] < capacity[m]:
            alloc[m] += 1
            remaining -= 1
    return alloc


def generate_candidates(opt_plan: OptimizationPlan, baseline: ExecutionPlan, *, max_trainings: int | None = None) -> list[Candidate]:
    """Randomized Search over the validated search spaces. Deterministic for a given seed."""
    budget = opt_plan.max_trainings if max_trainings is None else min(opt_plan.max_trainings, max_trainings)
    by_id = {m.model_id: m for m in baseline.models}
    ordered = sorted(opt_plan.models, key=lambda p: (p.priority, p.model_id))
    meta: dict[str, tuple[list[str], dict[str, list[Any]], int, int | None]] = {}
    capacity: dict[str, int] = {}
    for p in ordered:
        params = sorted(p.search_space)
        size = prod(len(p.search_space[n]) for n in params)
        base_idx = _baseline_index(params, p.search_space, by_id[p.model_id].hyperparameters)
        capacity[p.model_id] = size - (1 if base_idx is not None else 0)
        meta[p.model_id] = (params, p.search_space, size, base_idx)

    alloc = allocate_budget(capacity, [p.model_id for p in ordered], budget)
    candidates: list[Candidate] = []
    seen: set[str] = set()
    for p in ordered:
        n = alloc[p.model_id]
        if n == 0:
            continue
        params, space, size, base_idx = meta[p.model_id]
        rng = random.Random(f"{opt_plan.seed}:{p.model_id}")      # reproducible, independent per model
        picks = rng.sample(range(size), k=min(size, n + 1))
        picks = [i for i in picks if i != base_idx][:n]
        for i in picks:
            sampled = _decode(i, params, space)
            baseline_hp = by_id[p.model_id].hyperparameters
            overrides = {k: v for k, v in sampled.items() if _key(v) != _key(baseline_hp.get(k))}
            hp = {**baseline_hp, **sampled}
            h = config_hash(p.model_id, hp)
            if not overrides or h in seen:
                continue
            seen.add(h)
            candidates.append(Candidate(candidate_id=f"cand-{len(candidates) + 1:03d}", model_id=p.model_id,
                                        hyperparameters=hp, overrides=overrides, config_hash=h))
    if len(candidates) > budget:
        raise BudgetExceeded("Generated more candidates than the budget allows.")  # defensive; cannot happen
    return candidates
