from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from services.tracking.tracing import NullTracer, Tracer


@dataclass
class GraphDeps:
    """Everything the nodes need that must NOT live in the checkpointed state."""
    assessment: Any
    planning: Any
    execution: Any                 # ExecutionAgent (tool-based)
    critic: Any
    optimization_planner: Any
    catalogs: dict                 # models, preprocessing, metrics, splits, optimization
    output_dir: Path
    tracking: Any = None
    registry: Any = None
    reporting: Any = None
    tracer: Tracer = field(default_factory=NullTracer)
    max_revisions: int = 1
    optimization_max_trainings: int = 3
    random_state: int = 42

    def experiment_dir(self, experiment_id: str) -> Path:
        from services.validation.input_validator import ensure_within_directory, sanitize_identifier
        safe_id = sanitize_identifier(experiment_id, "experiment_id")
        root = Path(self.output_dir)
        return ensure_within_directory(root / safe_id, root, "experiment_dir")
