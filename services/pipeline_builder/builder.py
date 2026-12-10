
from sklearn.compose import ColumnTransformer
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import (
    OneHotEncoder,
    OrdinalEncoder,
    StandardScaler,
    MinMaxScaler,
    RobustScaler,
)

from core.contracts.schemas import ModelPlan, DatasetProfile


def build_preprocessing_pipeline(
    model_plan: ModelPlan,
    dataset_profile: DatasetProfile,
    preprocessing_catalog: dict,
    model_catalog: dict,
) -> ColumnTransformer:

    selected_features = model_plan.selected_features
    preprocessing = model_plan.preprocessing

    model_entries = [
        models[model_plan.algorithm]
        for models in model_catalog.values()
        if model_plan.algorithm in models
    ]

    if len(model_entries) != 1:
        raise ValueError(
            f"Model '{model_plan.algorithm}' "
            "must exist exactly once in the model catalog."
        )

    supports_missing_values = model_entries[0].get(
        "supports_missing_values"
    )

    if not isinstance(supports_missing_values, bool):
        raise ValueError(
            f"Model '{model_plan.algorithm}' must define "
            "'supports_missing_values' as a boolean."
        )

    if not selected_features:
        raise ValueError("Model must have at least one selected feature.")

    if len(selected_features) != len(set(selected_features)):
        raise ValueError("Selected features must not contain duplicates.")

    profile_map = {
        column.name: column
        for column in dataset_profile.columns
    }

    unknown_features = set(selected_features) - set(profile_map)

    if unknown_features:
        raise ValueError(
            f"Unknown selected features: {sorted(unknown_features)}"
        )

    extra_preprocessing = set(preprocessing) - set(selected_features)

    if extra_preprocessing:
        raise ValueError(
            "Preprocessing references unselected features: "
            f"{sorted(extra_preprocessing)}"
        )

    transformers = []

    ordering = preprocessing_catalog["ordering"]
    operation_order = {
        operation: index
        for index, operation in enumerate(ordering)
    }

    for index, column_name in enumerate(selected_features):

        column_profile = profile_map[column_name]
        semantic_type = column_profile.semantic_type

        if semantic_type == "boolean":
            semantic_type = "categorical"

        if semantic_type not in ("numerical", "categorical"):
            raise ValueError(
                f"Unsupported feature '{column_name}' "
                f"with semantic type '{semantic_type}'."
            )

        steps = preprocessing.get(column_name, [])

        has_missing_values = column_profile.missing_count > 0

        has_imputation = any(
            step.operation == "imputation"
            for step in steps
        )

        if (
            has_missing_values
            and not supports_missing_values
            and not has_imputation
        ):
            raise ValueError(
                f"Feature '{column_name}' contains missing values. "
                f"Model '{model_plan.algorithm}' requires imputation."
            )

        if not steps:
            transformers.append(
                (f"column_{index}", "passthrough", [column_name])
            )
            continue

        operations = [step.operation for step in steps]

        if len(operations) != len(set(operations)):
            raise ValueError(
                f"Duplicate preprocessing operation for '{column_name}'."
            )

        unknown_operations = set(operations) - set(operation_order)

        if unknown_operations:
            raise ValueError(
                f"Unsupported operations for '{column_name}': "
                f"{sorted(unknown_operations)}"
            )

        positions = [
            operation_order[operation]
            for operation in operations
        ]

        if positions != sorted(positions):
            raise ValueError(
                f"Invalid preprocessing order for '{column_name}'. "
                f"Expected: {ordering}"
            )

        pipeline_steps = []

        for step in steps:
            operation = step.operation
            parameters = dict(step.parameters)

            if operation == "imputation":
                transformer = _build_imputer(
                    semantic_type,
                    parameters,
                    preprocessing_catalog,
                )

            elif operation == "encoding":
                if semantic_type != "categorical":
                    raise ValueError(
                        f"Encoding is only allowed for categorical "
                        f"features. Invalid column: '{column_name}'."
                    )

                transformer = _build_encoder(
                    parameters,
                    preprocessing_catalog,
                )

            elif operation == "scaling":
                if semantic_type != "numerical":
                    raise ValueError(
                        f"Scaling is only allowed for numerical "
                        f"features. Invalid column: '{column_name}'."
                    )

                transformer = _build_scaler(
                    parameters,
                    preprocessing_catalog,
                )

            pipeline_steps.append((operation, transformer))

        column_pipeline = Pipeline(pipeline_steps)

        transformers.append(
            (f"column_{index}", column_pipeline, [column_name])
        )

    return ColumnTransformer(
        transformers=transformers,
        remainder="drop",
    )


def _build_imputer(
    semantic_type: str,
    parameters: dict,
    catalog: dict,
):
    section = catalog["imputation"][semantic_type]

    strategy = parameters.pop(
        "strategy",
        section["default"],
    )

    if strategy not in section["strategies"]:
        raise ValueError(
            f"Invalid imputation strategy '{strategy}' "
            f"for {semantic_type} features."
        )

    allowed_parameters = {"fill_value"}

    if set(parameters) - allowed_parameters:
        raise ValueError("Unsupported imputation parameters.")

    if strategy == "constant" and "fill_value" not in parameters:
        raise ValueError(
            "Constant imputation requires fill_value."
        )

    if strategy != "constant" and parameters:
        raise ValueError(
            "fill_value is only valid with constant imputation."
        )

    return SimpleImputer(
        strategy=strategy,
        **parameters,
    )


def _build_encoder(
    parameters: dict,
    catalog: dict,
):
    strategy = parameters.pop("strategy", None)

    strategies = catalog["encoding"]["strategies"]

    if strategy not in strategies:
        raise ValueError(
            f"Invalid encoding strategy: {strategy}"
        )

    config = strategies[strategy]
    allowed = config.get("allowed_parameters", {})
    defaults = config.get("default_parameters", {})

    _validate_parameters(parameters, allowed)

    resolved = {**defaults, **parameters}

    if strategy == "one_hot":
        resolved.setdefault("sparse_output", False)
        return OneHotEncoder(**resolved)

    if strategy == "ordinal":
        categories = parameters.get("categories")
        if not categories:
            raise ValueError("Ordinal encoding requires an explicit ordered 'categories' list.")
        return OrdinalEncoder(**resolved)

    raise ValueError(f"Unsupported encoding strategy: {strategy}")


def _build_scaler(
    parameters: dict,
    catalog: dict,
):
    strategy = parameters.pop("strategy", None)

    strategies = catalog["scaling"]["strategies"]

    if strategy not in strategies:
        raise ValueError(
            f"Invalid scaling strategy: {strategy}"
        )

    config = strategies[strategy]
    allowed = config.get("allowed_parameters", {})

    _validate_parameters(parameters, allowed)

    if strategy == "standard":
        if parameters:
            raise ValueError("StandardScaler has no supported parameters.")
        return StandardScaler()

    if strategy == "minmax":
        feature_range = parameters.get("feature_range", [0, 1])
        return MinMaxScaler(feature_range=tuple(feature_range))

    if strategy == "robust":
        if parameters:
            raise ValueError("RobustScaler has no supported parameters.")
        return RobustScaler()

    raise ValueError(f"Unsupported scaling strategy: {strategy}")


def _validate_parameters(
    parameters: dict,
    allowed_parameters: dict,
):
    for name, value in parameters.items():

        if name not in allowed_parameters:
            raise ValueError(
                f"Unsupported parameter: '{name}'."
            )

        if allowed_parameters[name] == [] and name == "categories":
            if not isinstance(value, list) or not value or any(not isinstance(group, list) or not group for group in value):
                raise ValueError("Ordinal 'categories' must be a non-empty list of ordered category lists.")
            continue
        if value not in allowed_parameters[name]:
            raise ValueError(
                f"Invalid value '{value}' for parameter '{name}'. "
                f"Allowed values: {allowed_parameters[name]}"
            )
