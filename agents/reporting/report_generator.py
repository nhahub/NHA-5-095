from __future__ import annotations
from datetime import datetime, timezone
from typing import Any
from .agentic_report_generator import generate_report


def _task_type(plan):
    return plan.get('task_context', {}).get('task_type', 'not available')


def _adapt_version(record, version):
    plan = version.get('execution_plan') or {}
    task = plan.get('task_context') or {}
    shared = plan.get('shared_configuration') or {}
    evaluation = shared.get('evaluation') or {}
    split = shared.get('data_split') or shared.get('split') or {}
    models = plan.get('models') or []
    result = {'status': version.get('execution_status', 'not available'),
              'model_results': version.get('model_results') or [],
              'failed_models': version.get('failed_models') or [],
              'error': version.get('execution_error'),
              'artifacts': {a.get('name', 'artifact'): a.get('path', 'not available') for a in (version.get('artifacts') or []) if isinstance(a, dict)}}
    result['model_results'] = [{**m, 'status': m.get('status', 'success')} for m in result['model_results']]
    old_plan = {
        'task_type': task.get('task_type', 'not available'),
        'feature_columns': list(dict.fromkeys(f for m in models for f in m.get('selected_features', []))),
        'preprocessing_steps': [f"{m.get('model_name', m.get('model_id', 'Model'))} — {col}: {step.get('operation', step.get('method', 'preprocessing'))}"
                                for m in models for col, steps in (m.get('preprocessing') or {}).items()
                                for step in steps],
        'split_strategy': f"{split.get('strategy', 'not available')} random_state={split.get('random_state', 'not available')}",
        'candidate_models': [m.get('model_name', m.get('algorithm', 'not available')) for m in models],
        'evaluation_metrics': [evaluation.get('primary_metric'), *(evaluation.get('secondary_metrics') or [])],
    }
    old_plan['evaluation_metrics'] = [x for x in old_plan['evaluation_metrics'] if x]
    critic = version.get('critic_evaluation') or {}
    feedback = critic.get('feedback') or {}
    recommendations = feedback.get('recommendations') or []
    old_critic = {
        'verdict': critic.get('verdict', 'not reached'),
        'summary': feedback.get('summary', 'No Critic summary recorded.'),
        'findings': [{'severity': 'recommendation', 'issue': r.get('target'),
                      'evidence': r.get('reason'), 'recommendation': r.get('requested_change')}
                     for r in recommendations],
        'revision_instructions': [r.get('requested_change') for r in recommendations],
        'limitations': [],
    }
    successful = len(result['model_results'])
    failed = len(result['failed_models'])
    analysis_summary = (f"{successful} model(s) completed successfully and {failed} model(s) failed; "
                        f"execution status: {result['status']}.")
    return {'experiment_id': record.get('experiment_id'), 'plan_version': version.get('plan_version'), 'plan': old_plan,
            'execution_result': result, 'critic': old_critic,
            'experiment_analysis': {'results_summary': analysis_summary,
                                    'next_action': 'continue' if critic.get('verdict') == 'accept' else 'review',
                                    'reason': 'Summary is derived from recorded execution results and Critic state.'},
            'critic_verdict': critic.get('verdict', 'not reached'),
            'critic_status': 'failed' if version.get('critic_error') else ('not_reached' if not critic else 'completed')}


class ReportGenerator:
    """Generate the full 7-section report used by Agentic_ML, mapped to PipeMind state."""
    def generate(self, *, approved_model, tracking_records, registry_records, report_context):
        history = []
        for record in tracking_records or []:
            for version in record.get('plan_versions', []):
                history.append(_adapt_version(record, version))
        # Iterations are plan versions within one Experiment; keep them distinct
        # and deterministic instead of presenting duplicate experiment IDs as separate experiments.
        history.sort(key=lambda item: (item.get('experiment_id') or '', item.get('plan_version') or 0))
        run_id = report_context.get('run_id', 'run')
        state = {
            'session_id': report_context.get('session_id') or run_id,
            'status': report_context.get('status', 'completed'),
            'experiment_count': len({h.get('experiment_id') for h in history}),
            'user_objective': report_context.get('objective'),
            'task_assessment': {'objective': report_context.get('objective'),
                                'task_type': report_context.get('task_type'),
                                'target': report_context.get('target_column'),
                                'constraints': []},
            'dataset_path': report_context.get('dataset_path'),
            'dataset_metadata': {'n_rows': report_context.get('row_count'),
                                 'columns': report_context.get('columns', []),
                                 'data_hash': report_context.get('dataset_hash')},
            'iteration_history': history,
            'final_message': report_context.get('final_message'),
        }
        if not history:
            # A useful report even if the tracking file is missing.
            state['iteration_history'] = []
        markdown = generate_report(state, metric_catalog=report_context.get('metric_catalog'),
                                   generated_at=datetime.now(timezone.utc).isoformat(timespec='seconds'))
        # The approved final model is authoritative: it may be an optimization candidate,
        # while the Critic verdict belongs to the reviewed baseline plan.
        final_lines = ["## 5. Final model", "", "**User-approved final model**", "",
                       f"- **Model:** {_safe(approved_model.get('model_name') or approved_model.get('model_id'))}",
                       f"- **Model ID:** `{_safe(approved_model.get('model_id'))}`",
                       f"- **Selection source:** {_safe(approved_model.get('source') or report_context.get('final_result_source') or 'baseline')}"]
        if approved_model.get('candidate_id'):
            final_lines.append(f"- **Optimization candidate:** `{_safe(approved_model.get('candidate_id'))}`")
        metrics = approved_model.get('metrics') or {}
        if metrics:
            final_lines += ["", "**Final evaluation metrics**", "", "| Metric | Value |", "|---|---:|"]
            final_lines.extend(f"| {_safe(key)} | {value:.4f} |" for key, value in metrics.items()
                               if isinstance(value, (int, float)) and not isinstance(value, bool))
        artifacts = approved_model.get('artifacts') or []
        if artifacts:
            final_lines += ["", "**Final model artifacts**"]
            for artifact in artifacts:
                if isinstance(artifact, dict):
                    final_lines.append(f"- **{_safe(artifact.get('name'))}** (`{_safe(artifact.get('artifact_type'))}`): `{_safe(artifact.get('path'))}`")
                else:
                    final_lines.append(f"- {_safe(artifact)}")
        else:
            final_lines += ["", "- **Final model artifacts:** not available"]
        if report_context.get('validation_score') is not None:
            final_lines += ["", f"- **Validation score (used for selection):** {report_context['validation_score']:.4f}"]
        if report_context.get('critic_warning'):
            final_lines += ["", f"> **Critic warning:** {_safe(report_context['critic_warning'])}"]
        if report_context.get('final_result_reason'):
            final_lines += ["", f"**Selection reason:** {_safe(report_context['final_result_reason'])}"]


        # Replace the historical baseline section with the actual user-approved final model.
        import re

        replacement = "\n".join(final_lines) + "\n\n"

        markdown = re.sub(
            r"## 5\. Final model.*?(?=\n## 6\. Reproducibility)",
            lambda _: replacement,
            markdown,
            flags=re.S,
        )

        # Adaptive, evidence-only analysis stays inside the existing Reporting Agent.
        # It changes explanations by task type but never invents unavailable metrics.
        analysis_lines = ["## Experiment analysis", ""]
        objective = report_context.get('objective') or 'not available'
        task_type = str(report_context.get('task_type') or 'unknown').lower()
        analysis_lines.append(f"**Objective:** {_safe(objective)}")
        analysis_lines.append(f"**Task type:** {_safe(task_type)}")
        final_models = report_context.get('final_models') or []
        primary = report_context.get('primary_metric')
        if primary:
            selected_metric = (approved_model.get('metrics') or {}).get(primary)
            if isinstance(selected_metric, (int, float)):
                analysis_lines.append(
                    f"The approved final model is {_safe(approved_model.get('model_name'))}; its held-out {primary} is "
                    f"{selected_metric:.4f}. Model and candidate selection is based on validation metrics; this test score is reported after selection and is not used to choose candidates."
                )
            ranked = [m for m in final_models if isinstance(m, dict) and isinstance((m.get('metrics') or {}).get(primary), (int, float))]
            if len(ranked) > 1:
                analysis_lines.append("Descriptive comparison on the final held-out test set (not used for selection):")
                analysis_lines.extend(
                    f"- {_safe(m.get('model_name'))}: {primary}={m['metrics'][primary]:.4f}"
                    for m in sorted(ranked, key=lambda m: m['metrics'][primary], reverse=True)
                )
        if task_type == 'classification':
            analysis_lines.append("For classification, interpret precision and recall together: precision reflects how reliable positive predictions are, while recall reflects how many actual positive cases are found. F1 balances the two when it is present in the recorded metrics.")
            confusion = (approved_model.get('diagnostics') or {}).get('confusion_matrix') or {}
            labels = confusion.get('labels') or []
            matrix = confusion.get('matrix') or []
            if labels and matrix and len(matrix) == len(labels):
                analysis_lines += ["", "**Confusion matrix (held-out test set)**", "", "| Actual / Predicted | " + " | ".join(_safe(v) for v in labels) + " |",
                                   "|---|" + "---:|" * len(labels)]
                for label, row in zip(labels, matrix):
                    analysis_lines.append("| " + _safe(label) + " | " + " | ".join(str(int(v)) for v in row) + " |")
            metrics = approved_model.get('metrics') or {}
            if 'average_precision' in metrics:
                analysis_lines.append(f"Recorded Average Precision (PR-AUC summary) is {metrics['average_precision']:.4f}.")
        elif task_type == 'regression':
            analysis_lines.append("For regression, MAE and RMSE describe prediction error in the target's units; RMSE penalizes larger errors more strongly. R² describes variance explained when it is available.")
        elif task_type == 'clustering':
            analysis_lines.append("For clustering, internal separation and compactness metrics can describe cluster structure, but they do not establish business usefulness without domain validation.")
        else:
            analysis_lines.append("Task-specific interpretation is limited because the task type is not recognized in the recorded context.")

        # Generalization evidence during development is train versus validation only.
        # The held-out test set is reserved for the one-time final-model evaluation.
        overfit_evidence = []
        for item in history:
            for model in (item.get('execution_result') or {}).get('model_results') or []:
                train = model.get('train_metrics') or {}
                validation = model.get('validation_metrics') or {}
                for metric_name, train_value in train.items():
                    validation_value = validation.get(metric_name)
                    if isinstance(train_value, (int, float)) and isinstance(validation_value, (int, float)):
                        gap = abs(float(train_value) - float(validation_value))
                        if gap >= 0.20:
                            overfit_evidence.append(
                                f"{model.get('model_name', model.get('model_id'))}: train {metric_name}={train_value:.4f} vs validation {metric_name}={validation_value:.4f} (absolute gap {gap:.4f})."
                            )
        if overfit_evidence:
            analysis_lines += ["", "**Potential generalization gaps**"]
            analysis_lines.extend(f"- {line}" for line in overfit_evidence)
        else:
            analysis_lines += ["", "No large train-to-validation metric gap (absolute difference >= 0.20) was identified from the recorded development metrics, or the required metrics were unavailable."]
        export_info = report_context.get('final_model_export') or {}
        if export_info.get('model_path'):
            analysis_lines += ["", f"**Deployment handoff artifact:** `{_safe(export_info['model_path'])}`",
                               f"**Model manifest:** `{_safe(export_info.get('manifest_path'))}`"]
        analysis_lines += ["", "**Interpretation limits:** Metrics describe this dataset and evaluation split only. They do not establish causal relationships or guarantee performance on future data.", ""]
        analysis_block = "\n".join(analysis_lines)
        marker = "## 6. Reproducibility"
        markdown = markdown.replace(marker, analysis_block + "\n\n" + marker, 1)

        optimization = report_context.get('optimization_outcome') or {}
        if optimization:
            optimization_lines = ["## Optimization history", "",
                f"- **Candidate attempts:** {optimization.get('candidate_attempts', 'not available')}",
                f"- **Actual trainings started:** {optimization.get('trainings_used', 'not available')} / {optimization.get('trainings_budget', 'not available')}",
                f"- **Infrastructure failures (no training started):** {optimization.get('infrastructure_failures', 0)}",
                f"- **Pre-training failures:** {optimization.get('pre_training_failures', 0)}",
                f"- **Improved:** {'yes' if optimization.get('improved') else 'no'}", "",
                "| Candidate | Model | Status | Hyperparameters | Validation metrics | Error |", "|---|---|---|---|---|---|"]
            candidates = {c.get('candidate_id'): c for c in optimization.get('candidates', []) if isinstance(c, dict)}
            for outcome in optimization.get('outcomes', []):
                result = outcome.get('result') or {}
                candidate = candidates.get(outcome.get('candidate_id'), {})
                params = ', '.join(f"{k}={v}" for k, v in (candidate.get('hyperparameters') or {}).items()) or 'not available'
                metric_values = result.get('validation_metrics') or {}
                metric_text = ', '.join(f"{k}={v:.4f}" for k, v in metric_values.items()
                                        if isinstance(v, (int, float))) or 'not available'
                optimization_lines.append(f"| {_safe(outcome.get('candidate_id'))} | {_safe(outcome.get('model_id'))} | {_safe(outcome.get('status'))} | {_safe(params)} | {_safe(metric_text)} | {_safe(outcome.get('error') or '-') } |")
            if optimization.get('decisions'):
                optimization_lines += ["", "**Selection decisions**"]
                for decision in optimization['decisions']:
                    optimization_lines.append(
                        f"- **{_safe(decision.get('model_id'))}:** selected `{_safe(decision.get('selected'))}`; "
                        f"baseline={_safe(decision.get('baseline_value'))}; selected={_safe(decision.get('selected_value'))}; "
                        f"reason: {_safe(decision.get('reason'))}")
            optimization_lines.extend(f"- Note: {_safe(note)}" for note in optimization.get('notes', []))
            marker = "## 6. Reproducibility"
            markdown = markdown.replace(marker, "\n".join(optimization_lines) + "\n\n" + marker, 1)
        failure_details = []
        for item in history:
            result = item.get('execution_result') or {}
            for failed in result.get('failed_models') or []:
                failure_details.append((item.get('experiment_id'), failed.get('model_name'), failed.get('error')))
        if failure_details:
            appendix = ["## Appendix: Detailed failure logs", ""]
            for experiment_id, model_name, error in failure_details:
                appendix += [f"### {_safe(experiment_id)} — {_safe(model_name)}", "", "```text",
                             str(error or 'No detailed error was recorded.'), "```", ""]
            markdown += "\n".join(appendix)
        return markdown


def _safe(value):
    return str(value if value not in (None, '') else 'not available').replace('|', '\\|').replace('\n', ' ')
