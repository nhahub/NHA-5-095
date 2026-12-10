
from core.contracts.schemas import (
    Phase1Output,
    Phase2Output,
    ExecutionPlan,
    ValidationResult,
    ValidationIssue,
    TaskType,
)


def _result(stage, errors):
    return ValidationResult(
        stage=stage,
        is_valid=not errors,
        errors=errors,
    )


def validate_phase1(
    output: Phase1Output,
    columns: set[str],
    *,
    task_type: TaskType | str | None = None,
    target_column: str | None = None,
    excluded_columns: list | set[str] | None = None,
    dataset_profile=None,
    model_catalog: dict | None = None,
    preprocessing_catalog: dict | None = None,
) -> ValidationResult:
    """Validate Planning Phase 1 output against dataset and catalog constraints.

    The original ``output, columns`` call remains supported. Passing the optional
    context enables semantic-type, target, exclusion, and catalog validation.
    """
    errors = []

    task_value = task_type.value if isinstance(task_type, TaskType) else task_type
    excluded = set()
    for item in excluded_columns or []:
        if isinstance(item, str):
            excluded.add(item)
        elif isinstance(item, dict):
            name = item.get("column") or item.get("name")
            if name:
                excluded.add(name)
        else:
            name = getattr(item, "column", None)
            if name:
                excluded.add(name)

    profile_map = {}
    if dataset_profile is not None:
        profile_columns = getattr(dataset_profile, "columns", None)
        if profile_columns is None and isinstance(dataset_profile, dict):
            profile_columns = dataset_profile.get("columns", [])
        for column in profile_columns or []:
            if isinstance(column, dict):
                profile_map[column["name"]] = column
            else:
                profile_map[column.name] = column

    def add(code, field, message, suggestion=None):
        errors.append(ValidationIssue(
            code=code,
            field=field,
            message=message,
            suggestion=suggestion,
        ))

    if output.clarification_needed:
        if output.models:
            add(
                "MODELS_PRESENT_DURING_CLARIFICATION",
                "models",
                "Models must be empty while Planning is waiting for clarification.",
            )
        return _result("phase1", errors)

    seen_model_ids = set()
    for model in output.models:
        field = f"models.{model.model_id}"

        if model.model_id in seen_model_ids:
            add("DUPLICATE_MODEL_ID", f"{field}.model_id", "Model IDs must be unique.")
        seen_model_ids.add(model.model_id)

        if model_catalog is not None:
            task_models = model_catalog.get(task_value, {}) if task_value else {}
            if model.algorithm not in task_models:
                add(
                    "MODEL_NOT_IN_CATALOG",
                    f"{field}.algorithm",
                    f"Model '{model.algorithm}' is not available in the catalog for task '{task_value}'.",
                    f"Allowed models: {sorted(task_models)}",
                )
            model_entry = task_models.get(model.algorithm, {})
        else:
            model_entry = {}

        if len(model.selected_features) != len(set(model.selected_features)):
            add("DUPLICATE_FEATURE", f"{field}.selected_features", "Selected features must be unique.")

        selected = set(model.selected_features)
        unknown = selected - columns
        if unknown:
            add("UNKNOWN_FEATURE", f"{field}.selected_features", f"Unknown columns: {sorted(unknown)}")

        if target_column and target_column in selected:
            add("TARGET_LEAKAGE", f"{field}.selected_features", "Target cannot be selected as a feature.")

        excluded_selected = selected & excluded
        if excluded_selected:
            add("EXCLUDED_FEATURE_SELECTED", f"{field}.selected_features", f"Excluded columns were selected: {sorted(excluded_selected)}")

        extra = set(model.preprocessing) - selected
        if extra:
            add(
                "PREPROCESSING_FEATURE_NOT_SELECTED",
                f"{field}.preprocessing",
                f"Preprocessing references unselected columns: {sorted(extra)}",
            )

        supports_missing = model_entry.get("supports_missing_values")
        for feature in model.selected_features:
            profile = profile_map.get(feature)
            if profile is None:
                continue
            semantic_type = profile.get("semantic_type") if isinstance(profile, dict) else profile.semantic_type
            missing_count = profile.get("missing_count", 0) if isinstance(profile, dict) else profile.missing_count
            if semantic_type == "boolean":
                semantic_type = "categorical"
            feature_field = f"{field}.preprocessing.{feature}"

            if semantic_type not in {"numerical", "categorical"}:
                add("UNSUPPORTED_FEATURE_TYPE", f"{field}.selected_features", f"Feature '{feature}' has unsupported semantic type '{semantic_type}'.")
                continue

            steps = model.preprocessing.get(feature, [])
            operations = [step.operation for step in steps]
            if len(operations) != len(set(operations)):
                add("DUPLICATE_PREPROCESSING_OPERATION", feature_field, "A preprocessing operation may appear only once per feature.")

            if preprocessing_catalog is not None:
                ordering = preprocessing_catalog.get("ordering", [])
                unknown_ops = set(operations) - set(ordering)
                if unknown_ops:
                    add("UNKNOWN_PREPROCESSING_OPERATION", feature_field, f"Unsupported operations: {sorted(unknown_ops)}")
                positions = [ordering.index(op) for op in operations if op in ordering]
                if positions != sorted(positions):
                    add("INVALID_PREPROCESSING_ORDER", feature_field, f"Operations must follow this order: {ordering}")

            if missing_count and supports_missing is False and "imputation" not in operations:
                add("MISSING_IMPUTATION", feature_field, f"Feature '{feature}' contains missing values but model '{model.algorithm}' does not support them.")

            if semantic_type == "categorical" and "encoding" not in operations:
                add("MISSING_ENCODING", feature_field, f"Categorical feature '{feature}' must be encoded.")

            for step in steps:
                operation = step.operation
                params = dict(step.parameters)
                if operation == "imputation" and preprocessing_catalog is not None:
                    section = preprocessing_catalog.get("imputation", {}).get(semantic_type, {})
                    strategy = params.pop("strategy", section.get("default"))
                    if strategy not in section.get("strategies", []):
                        add("INVALID_IMPUTATION_STRATEGY", feature_field, f"Invalid imputation strategy '{strategy}' for {semantic_type} feature '{feature}'.")
                    if strategy == "constant":
                        if "fill_value" not in params:
                            add("MISSING_FILL_VALUE", feature_field, "Constant imputation requires fill_value.")
                        params.pop("fill_value", None)
                    if params:
                        add("INVALID_IMPUTATION_PARAMETERS", feature_field, f"Unsupported imputation parameters: {sorted(params)}")
                elif operation == "encoding":
                    if semantic_type != "categorical":
                        add("ENCODING_NON_CATEGORICAL", feature_field, "Encoding is only allowed for categorical/boolean features.")
                    if preprocessing_catalog is not None:
                        strategies = preprocessing_catalog.get("encoding", {}).get("strategies", {})
                        strategy = params.pop("strategy", None)
                        config = strategies.get(strategy)
                        if config is None:
                            add("INVALID_ENCODING_STRATEGY", feature_field, f"Invalid encoding strategy '{strategy}'.")
                        else:
                            allowed = config.get("allowed_parameters", {})
                            defaults = config.get("default_parameters", {})
                            for name, value in params.items():
                                if name == "categories" and strategy == "ordinal":
                                    if not isinstance(value, list) or not value or any(not isinstance(group, list) or not group for group in value):
                                        add("INVALID_ORDINAL_CATEGORY_ORDER", feature_field, "Ordinal encoding requires explicit non-empty ordered category lists.")
                                elif name not in allowed or value not in allowed[name]:
                                    add("INVALID_ENCODING_PARAMETER", feature_field, f"Invalid encoding parameter '{name}' or value '{value}'.")
                            if strategy == "ordinal" and "categories" not in params:
                                add("MISSING_ORDINAL_CATEGORY_ORDER", feature_field, "Ordinal encoding requires an explicit category order; use one-hot encoding if no order is known.")
                            params.clear()
                elif operation == "scaling":
                    if semantic_type != "numerical":
                        add("SCALING_NON_NUMERICAL", feature_field, "Scaling is only allowed for numerical features.")
                    if any(step.operation == "encoding" and step.parameters.get("strategy") == "one_hot" for step in steps):
                        add("SCALING_ONE_HOT_FEATURE", feature_field, "One-hot encoded features must not be scaled.")
                    if preprocessing_catalog is not None:
                        strategies = preprocessing_catalog.get("scaling", {}).get("strategies", {})
                        strategy = params.pop("strategy", None)
                        config = strategies.get(strategy)
                        if config is None:
                            add("INVALID_SCALING_STRATEGY", feature_field, f"Invalid scaling strategy '{strategy}'.")
                        else:
                            allowed = config.get("allowed_parameters", {})
                            for name, value in params.items():
                                if name not in allowed or value not in allowed[name]:
                                    add("INVALID_SCALING_PARAMETER", feature_field, f"Invalid scaling parameter '{name}' or value '{value}'.")
                            params.clear()
                if params:
                    add("UNSUPPORTED_PREPROCESSING_PARAMETERS", feature_field, f"Unsupported parameters for '{operation}': {sorted(params)}")

    return _result("phase1", errors)


def validate_phase2(
    output: Phase2Output,
    task_type: TaskType,
) -> ValidationResult:

    errors = []
    cfg = output.shared_configuration

    # Validate primary metric.
    if not cfg.evaluation.primary_metric:
        errors.append(
            ValidationIssue(
                code="MISSING_PRIMARY_METRIC",
                field="shared_configuration.evaluation.primary_metric",
                message="A primary metric is required.",
            )
        )

    # Validate split strategy against task type.
    strategy = cfg.data_split.strategy

    allowed_strategies = {
        "classification": {
            "stratified",
            "random",
            "kfold",
        },
        "regression": {
            "random",
            "kfold",
        },
        "clustering": {
            "full_dataset",
        },
    }

    task_value = (
        task_type.value
        if isinstance(task_type, TaskType)
        else task_type
    )

    allowed = allowed_strategies.get(task_value, set())

    if strategy not in allowed:
        errors.append(
            ValidationIssue(
                code="INVALID_DATA_SPLIT_STRATEGY",
                field="shared_configuration.data_split.strategy",
                message=(
                    f"Strategy '{strategy}' is not supported "
                    f"for task type '{task_value}'."
                ),
                suggestion=(
                    f"Allowed strategies: {sorted(allowed)}"
                ),
            )
        )

    return _result("phase2", errors)


def validate_execution_plan(
    plan: ExecutionPlan,
    columns: set[str],
) -> ValidationResult:

    errors = []

    target_column = plan.task_context.target_column

    for model in plan.models:

        unknown = (
            set(model.selected_features) - columns
        )

        if unknown:
            errors.append(
                ValidationIssue(
                    code="UNKNOWN_FEATURE",
                    field=f"models.{model.model_id}.selected_features",
                    message=f"Plan contains unknown features: {sorted(unknown)}",
                )
            )

        if (
            target_column is not None
            and target_column in model.selected_features
        ):
            errors.append(
                ValidationIssue(
                    code="TARGET_LEAKAGE",
                    field=f"models.{model.model_id}.selected_features",
                    message="Target cannot be a selected feature.",
                )
            )

    return _result("execution_plan", errors)
