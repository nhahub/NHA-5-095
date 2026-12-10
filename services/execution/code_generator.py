from __future__ import annotations

import json
import re
from typing import Any
from services.tracking.tracing import llm_callbacks

SYSTEM_PROMPT = """You are PipeMind's per-model ML training code generator.
Generate exactly one complete, executable Python script named train.py.
The script runs in an isolated E2B Code Interpreter sandbox.

==================================================
INPUT FILES
==================================================

The following files exist in the current working directory:

- dataset.csv (development-only subset containing train + validation rows; held-out test rows are absent)
- model_config.json
- preprocessing_config.json
- execution_config.json
- split_indices.json

These files are the authoritative source of configuration values.
Read their contents at runtime using Python's json module.

IMPORTANT:
The planning payload in the user message is contextual information.
It is NOT the JSON content of the input files.
Never assume that the planning payload structure matches the input file structure.

==================================================
EXACT JSON FILE CONTRACTS
==================================================

1. model_config.json

This file has a FLAT structure.
All keys are at the root level.

Expected structure:

{
    "model_id": "string",
    "algorithm": "string",
    "model_name": "string",
    "selected_features": ["feature_1", "feature_2"],
    "hyperparameters": {},
    "target_column": "string",
    "task_type": "classification or regression"
}

Read values using these exact paths:

model_config["model_id"]
model_config["algorithm"]
model_config["model_name"]
model_config["selected_features"]
model_config["hyperparameters"]
model_config["target_column"]
model_config["task_type"]

NEVER expect nested structures such as:

model_config["model"]
model_config["task_context"]

2. preprocessing_config.json

This file is a root-level mapping of feature names
to their ordered preprocessing steps.

Expected structure:

{
    "feature_name": [
        {
            "operation": "imputation",
            "parameters": {
                "strategy": "median"
            }
        },
        {
            "operation": "encoding",
            "parameters": {
                "strategy": "one_hot",
                "handle_unknown": "ignore"
            }
        }
    ]
}

Features without preprocessing steps have an empty list.

Read steps using:

preprocessing_config[feature_name]

Build preprocessing independently for this model.
Preserve the supplied feature order and operation order.
Do not read preprocessing from model_config.json.

3. execution_config.json

Expected structure:

{
    "data_split": {
        "strategy": "stratified or random",
        "test_size": 0.2,
        "n_splits": null,
        "random_state": 42
    },
    "evaluation": {
        "primary_metric": "f1",
        "secondary_metrics": ["roc_auc"]
    }
}

Read values using:

execution_config["data_split"]
execution_config["evaluation"]

The configured metrics are:
- evaluation["primary_metric"]
- evaluation["secondary_metrics"]

Calculate exactly these metrics.

==================================================
CONFIGURATION RULES
==================================================

- The four JSON files are authoritative.
- Never invent alternative JSON structures or key names.
- Never substitute values from the planning payload for missing file values.
- If a required key is missing, raise a clear ValueError identifying the file and key.
- Do not change the selected features, target, algorithm,
  hyperparameters, metrics, or split configuration.
- Do not add preprocessing operations that are not supplied.
- Do not apply preprocessing globally or share it between models.

==================================================
TRAINING REQUIREMENTS
==================================================

1. Follow the supplied model configuration exactly. Resolve estimator parameters in code:
   set random_state from execution_config.data_split.random_state when supported;
   set n_jobs=-1 when supported and meaningful, verbose=0, and warm_start=False
   when those parameters are supported.
   These are code-owned controls and must not be requested from Planning.

2. Build preprocessing independently for this model from
   preprocessing_config.json.
   Apply imputation, encoding, and scaling in the supplied order,
   per feature.

3. Use sklearn Pipeline so preprocessing is fitted only on training data.

4. Support task_type classification and regression only.
   If an unsupported task is supplied, raise a clear ValueError.

5. Use split_indices.json as the single source of development row indices.
   Do not call train_test_split or generate a split independently.
   Read train_indices and validation_indices and select rows with iloc.
   The test_indices are deliberately withheld from this development sandbox.
   The supplied dataset.csv is a development-only subset of the single cleaned execution dataset.
   It contains only train + validation rows; held-out test rows are physically absent.
   Exact duplicates/all-null rows were removed during profiling and missing targets
   were removed before the parent created the split. Do not drop, reorder, or change
   rows. Apply the supplied remapped indices exactly.

6. Calculate every configured metric on TRAIN and VALIDATION rows only using execution_config.json. Never access or evaluate held-out test rows.

   The configured metrics are metric names only.
   Do not expect or read average or pos_label parameters.

   For binary classification, calculate f1, precision, and recall for the positive class
   (use class label 1 when available, otherwise the lexicographically last class).
   For multiclass classification, use average="macro". Always use zero_division=0.

   For metrics without parameters, use their appropriate
   task-specific implementation.

7. Calculate every configured metric.

   Classification metrics may include:
   - accuracy
   - balanced_accuracy
   - f1
   - precision
   - recall
   - roc_auc
   - average_precision (binary classification; use positive-class scores)

   For ROC AUC and average_precision, use predict_proba or decision_function.
   average_precision is binary-only and must use the positive-class score.
   Raise a clear error if a required score is unavailable.

   Regression metrics may include:
   - mae
   - mse
   - rmse
   - r2

8. training_time measures pipeline.fit only,
   including preprocessing and model fitting.
   Do not include splitting, prediction, metric calculation,
   or serialization.

9. For train/test evaluation, metric_std must be an empty object {}.

10. Save the fitted Pipeline to model.pkl using joblib.dump. Write results.json containing:
    - model_id, algorithm, model_name
    - metrics: empty object {}
    - metric_std: empty object {}
    - training_time
    - train_metrics (configured metrics measured on training rows; keys must be exact metric names, e.g. "f1", never "train_f1")
    - validation_metrics (configured metrics measured on validation rows; keys must be exact metric names, e.g. "f1", never "validation_f1")
    - test_index_hash (opaque integrity hash only; do not use test rows)
    - validation_index_hash
    - diagnostics: empty object {}
    Test metrics and test diagnostics are calculated later by PipeMind's trusted
    final-evaluation step, after the final model has been selected.

11. Use only Python standard library plus pandas, numpy,
    scipy, scikit-learn, and joblib.

12. No network access, subprocesses, shell commands,
    environment inspection, dynamic imports, eval, exec,
    or file access outside the current working directory.

13. Print a concise success message after writing both outputs.

==================================================
OUTPUT REQUIREMENTS
==================================================

Required output files:
- model.pkl
- results.json

Generate exactly one complete Python script named train.py.

Return code only.
Do not wrap it in Markdown fences.
Do not add explanations.
""".strip()


class LLMCodeGenerator:
    """Generates one complete train.py per ModelPlan using an injected chat model."""

    def __init__(self, llm: Any):
        if llm is None:
            raise ValueError("Code Generator requires an LLM instance.")
        self.llm = llm

    def generate(self, *, execution_plan, model_plan, dataset_profile, repair_feedback: str | None = None) -> str:
        payload = {
            "experiment_id": execution_plan.experiment_id,
            "plan_version": execution_plan.plan_version,
            "task_context": execution_plan.task_context.model_dump(mode="json"),
            "shared_configuration": execution_plan.shared_configuration.model_dump(mode="json"),
            "model": model_plan.model_dump(mode="json"),
            "dataset_profile": dataset_profile.model_dump(mode="json"),
            "repair_feedback": repair_feedback,

            "input_file_contract": {
                "dataset.csv": {
                    "structure": "Development-only CSV containing train and validation rows only. Held-out test rows are not included."
                },
                "model_config.json": {
                    "structure": "Flat JSON object. All keys are at root level.",
                    "root_keys": [
                        "model_id",
                        "algorithm",
                        "model_name",
                        "selected_features",
                        "hyperparameters",
                        "target_column",
                        "task_type"
                    ]
                },
                "preprocessing_config.json": {
                    "structure": "Root-level mapping of feature names to ordered lists of preprocessing steps.",
                    "step_keys": ["operation", "parameters"]
                },
                "execution_config.json": {
                    "structure": "JSON object containing data_split and evaluation.",
                    "root_keys": ["data_split", "evaluation"]
                },
                "split_indices.json": {
                    "structure": "Development-only JSON object with train_indices, validation_indices, validation_index_hash and test_index_hash. It deliberately contains NO test_indices."
                }
            },
        }
        response = self.llm.invoke(
            [
                ("system", SYSTEM_PROMPT),
                ("human", "Generate train.py for this exact model configuration:\n" + json.dumps(payload, ensure_ascii=False, indent=2, default=str)),
            ], **llm_callbacks("execution_code_generation"))
        content = getattr(response, "content", response)
        if isinstance(content, list):
            content = "\n".join(
                item.get("text", "") if isinstance(item, dict) else str(item)
                for item in content
            )
        if not isinstance(content, str) or not content.strip():
            raise ValueError("Code Generator returned an empty response.")
        return _strip_code_fence(content)


def _strip_code_fence(content: str) -> str:
    text = content.strip()
    match = re.fullmatch(r"```(?:python)?\s*(.*?)\s*```", text, flags=re.IGNORECASE | re.DOTALL)
    return match.group(1).strip() if match else text
