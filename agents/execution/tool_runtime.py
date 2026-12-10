from __future__ import annotations

import json
from typing import Any, Callable

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import StructuredTool

from agents.execution.prompts import system_prompt_for
from agents.execution.tools import ExecutionToolbox, TOOL_SPECS
from core.contracts.execution_request import ExecutionToolOutcome, ExecutionRequest
from core.contracts.schemas import ModelResult
from services.execution.code_policy import ModelCodeValidator
from services.execution.sandbox_session import SandboxSession
from services.tracking.tracing import NullTracer, Tracer, extract_usage, llm_callbacks


class ExecutionToolResult:
    """Outcome + verified binary outputs. Plain class: carries bytes."""
    def __init__(self, outcome: ExecutionToolOutcome, model_result: ModelResult | None, outputs: dict[str, bytes]):
        self.outcome, self.model_result, self.outputs = outcome, model_result, outputs


def build_langchain_tools(toolbox: ExecutionToolbox) -> list[StructuredTool]:
    tools = []
    for name, (description, schema) in TOOL_SPECS.items():
        tools.append(StructuredTool.from_function(
            func=(lambda _n=name, **kw: toolbox.dispatch(_n, kw)),
            name=name, description=description, args_schema=schema))
    return tools


class ExecutionToolRuntime:
    def __init__(self, *, llm: Any, session_factory: Callable[[], SandboxSession],
                 validator: ModelCodeValidator | None = None, max_repairs: int = 2, max_steps: int = 14,
                 tracer: Tracer | None = None, model_label: str | None = None, provider_label: str | None = None):
        if llm is None:
            raise ValueError("Execution Agent requires an LLM that supports tool calling.")
        self.llm, self.session_factory = llm, session_factory
        self.validator = validator or ModelCodeValidator()
        self.max_repairs, self.max_steps = max_repairs, max_steps
        self.tracer = tracer or NullTracer()
        self.model_label, self.provider_label = model_label, provider_label

    def run(self, *, request: ExecutionRequest, input_files: dict[str, str | bytes], plan_context: dict) -> ExecutionToolResult:  # type: ignore[override]
        if not isinstance(request, ExecutionRequest):
            request = ExecutionRequest.model_validate(request)
        system = system_prompt_for(request.mode)  # explicit mode -> prompt; never inferred from text
        session = self.session_factory()
        toolbox = ExecutionToolbox(session=session, request=request, input_files=input_files,
                                validator=self.validator, max_repairs=self.max_repairs)
        payload = {
            "mode": request.mode,
            "request": request.model_dump(mode="json"),
            "task_context": plan_context.get("task_context"),
            "shared_configuration": plan_context.get("shared_configuration"),
            "dataset_profile": plan_context.get("dataset_profile"),
            "input_files": sorted(input_files),
            "max_repairs": self.max_repairs,
        }
        messages: list[Any] = [SystemMessage(content=system),
                               HumanMessage(content="Implement and run this model.\n" + json.dumps(payload, ensure_ascii=False, default=str))]
        steps = 0
        try:
            with self.tracer.span("execution_agent", kind="agent",
                                  metadata={"mode": request.mode, "model_id": request.model.model_id,
                                            "candidate_id": request.candidate_id}) as agent_span:
                bound = self.llm.bind_tools(build_langchain_tools(toolbox))
                for _ in range(self.max_steps):
                    steps += 1
                    with self.tracer.span("execution_llm_call", kind="generation") as gen:
                        ai = bound.invoke(messages, **llm_callbacks("execution_agent"))
                        gen.update(model=self.model_label, provider=self.provider_label, usage=extract_usage(ai))
                    messages.append(ai)
                    calls = getattr(ai, "tool_calls", None) or []
                    if not calls:
                        break
                    for call in calls:
                        with self.tracer.span(f"tool:{call['name']}", kind="tool", input=call.get("args")) as ts:
                            result = toolbox.dispatch(call["name"], call.get("args") or {})
                            ts.update(output=result[:500], error=result if result.startswith("TOOL_ERROR") else None)
                        messages.append(ToolMessage(content=result, tool_call_id=call["id"]))
                    if (toolbox.succeeded or toolbox.exhausted
                            or toolbox.last_error_stage == "infrastructure"
                            or (toolbox.last_error_stage == "sandbox_execution" and not toolbox.created)):
                        break
                agent_span.update(output={"succeeded": toolbox.succeeded, "failures": toolbox.failures, "steps": steps})
        except Exception as exc:
            text = f"{type(exc).__name__}: {exc}"
            from agents.execution.tools import is_configuration_problem, is_infrastructure_error
            stage = "infrastructure" if (is_infrastructure_error(text, exc) or is_configuration_problem(text, exc)) else "code_generation"
            return ExecutionToolResult(self._outcome(toolbox, steps, "failed", stage, text), None, {})
        finally:
            session.close()

        if toolbox.succeeded and toolbox.model_result is not None:
            return ExecutionToolResult(self._outcome(toolbox, steps, "success"), toolbox.model_result, toolbox.outputs)
        if toolbox.last_error_stage:
            stage, error = toolbox.last_error_stage, toolbox.last_error or "unknown error"
        elif toolbox.script is None:
            stage, error = "code_generation", "The agent never wrote train.py."
        else:
            stage, error = "sandbox_execution", "The agent stopped without a successful run."
        return ExecutionToolResult(self._outcome(toolbox, steps, "failed", stage, error), None, {})

    @staticmethod
    def _outcome(tb: ExecutionToolbox, steps: int, status: str, stage: str | None = None, error: str | None = None) -> ExecutionToolOutcome:
        return ExecutionToolOutcome(status=status, failure_stage=stage, error=error, script=tb.script,
                             repairs_used=tb.repairs_used, steps_used=steps, training_started=tb.training_started,
                             tool_calls=list(tb.calls), logs=tb.log_text)
