"""Contract and security tests for PipeMind's FastAPI HTTP service (services/api_server.py)."""
from __future__ import annotations

import json

from fastapi.testclient import TestClient

from config import settings as settings_mod
from services import api_server

SAMPLE_CSV = (
    b"order_date,region,amount,qty\n"
    b"2025-01-05,Cairo,100.0,2\n"
    b"2025-02-06,Giza,150.0,3\n"
    b"2025-03-07,Cairo,200.0,4\n"
    b"2025-04-08,Alexandria,250.0,5\n"
    b"2025-05-09,Cairo,9000.0,6\n"
    b"2025-05-09,Cairo,9000.0,6\n"
)


def _client(monkeypatch, *, api_key: str | None = None) -> TestClient:
    cfg = settings_mod.settings
    new_ai = settings_mod.AiServiceConfig(host="127.0.0.1", port=8001, api_key=api_key)
    patched = cfg.__class__(**{**cfg.__dict__, "ai_service": new_ai})
    monkeypatch.setattr(api_server, "settings", patched)
    return TestClient(api_server.app)


def test_health_and_readiness_endpoints(monkeypatch):
    client = _client(monkeypatch)
    r1 = client.get("/health")
    assert r1.status_code == 200
    assert r1.json()["status"] == "healthy"
    assert "X-Correlation-Id" in r1.headers

    r2 = client.get("/health/ready")
    assert r2.status_code == 200
    assert r2.json()["status"] == "ready"


def test_internal_key_enforced_when_configured(monkeypatch):
    client = _client(monkeypatch, api_key="secret-key-123")
    r_unauth = client.post("/api/v1/profile", files={"file": ("data.csv", SAMPLE_CSV, "text/csv")})
    assert r_unauth.status_code == 401

    r_bad = client.post(
        "/api/v1/profile",
        headers={"X-Internal-Key": "wrong"},
        files={"file": ("data.csv", SAMPLE_CSV, "text/csv")},
    )
    assert r_bad.status_code == 401

    r_ok = client.post(
        "/api/v1/profile",
        headers={"X-Internal-Key": "secret-key-123"},
        files={"file": ("data.csv", SAMPLE_CSV, "text/csv")},
    )
    assert r_ok.status_code == 200
    body = r_ok.json()
    assert body["row_count"] == 6
    assert body["duplicate_rows"] == 1
    assert body["columns"]["amount"]["type"] == "numeric"


def test_quality_metrics_anomalies_cleaning_forecast_and_pdf(monkeypatch):
    client = _client(monkeypatch)

    q = client.post("/api/v1/quality", files={"file": ("data.csv", SAMPLE_CSV, "text/csv")})
    assert q.status_code == 200
    assert 0 <= q.json()["score"] <= 100
    assert any("duplicate" in i["issue"].lower() for i in q.json()["issues"])

    m = client.post(
        "/api/v1/metrics",
        files={"file": ("data.csv", SAMPLE_CSV, "text/csv")},
        data={
            "request_str": json.dumps({
                "metric_types": ["numeric_summary", "group_aggregation", "group_counts"],
                "group_by": "region",
                "value_columns": ["amount"],
                "top_n": 5,
            })
        },
    )
    assert m.status_code == 200
    mj = m.json()
    assert "amount" in mj["numeric_summary"]
    assert "Cairo" in mj["group_aggregation"]["amount"]["labels"]
    assert "Cairo" in mj["group_counts"]["labels"]

    a = client.post(
        "/api/v1/anomalies",
        files={"file": ("data.csv", SAMPLE_CSV, "text/csv")},
        data={"request_str": json.dumps({"columns": ["amount"], "method": "iqr", "threshold": 1.5})},
    )
    assert a.status_code == 200
    assert "total_anomalies" in a.json()

    f = client.post(
        "/api/v1/forecast",
        files={"file": ("data.csv", SAMPLE_CSV, "text/csv")},
        data={
            "request_str": json.dumps({
                "date_column": "order_date",
                "target_column": "amount",
                "horizon_months": 3,
                "aggregation": "sum",
            })
        },
    )
    assert f.status_code == 200
    fj = f.json()
    assert len(fj["forecast"]) == 3
    assert fj["selected_model"] in {"linear_trend", "naive_last", "damped_trend"}

    cp = client.post(
        "/api/v1/cleaning/preview",
        files={"file": ("data.csv", SAMPLE_CSV, "text/csv")},
        data={"request_str": json.dumps({"operations": [{"operation": "remove_duplicates", "params": {}}]})},
    )
    assert cp.status_code == 200
    assert cp.json()["rows_removed"] == 1

    ce = client.post(
        "/api/v1/cleaning/execute",
        files={"file": ("data.csv", SAMPLE_CSV, "text/csv")},
        data={"request_str": json.dumps({"operations": [{"operation": "remove_duplicates", "params": {}}]})},
    )
    assert ce.status_code == 200
    assert b"text/csv" in ce.headers["content-type"].encode()
    assert len(ce.content.decode().strip().splitlines()) == 6

    pdf = client.post("/api/v1/reports/pdf", json={"html": "<h1>Sales Report</h1><p>Revenue is up.</p>"})
    assert pdf.status_code == 200
    assert pdf.headers["content-type"] == "application/pdf"
    assert pdf.content.startswith(b"%PDF")


def test_ai_analyze_and_chat_deterministic_without_llm(monkeypatch):
    from services.analytics import llm_qa

    monkeypatch.setattr(llm_qa, "_pick_llm", lambda: None)
    client = _client(monkeypatch)
    r1 = client.post(
        "/api/v1/ai/analyze",
        json={"question": "Summarize rows", "dataset_name": "sales", "row_count": 6, "column_count": 4},
    )
    assert r1.status_code == 200
    assert "answer" in r1.json()

    r2 = client.post(
        "/api/v1/ai/chat",
        json={
            "messages": [
                {"role": "user", "content": "First question"},
                {"role": "assistant", "content": "First answer"},
                {"role": "user", "content": "How many rows?"},
            ],
            "dataset_context": {"row_count": 6},
        },
    )
    assert r2.status_code == 200
    assert isinstance(r2.json()["response"], str)

    r3 = client.post(
        "/api/v1/ai/chat/stream",
        json={"messages": [{"role": "user", "content": "Stream summary"}], "dataset_context": {"row_count": 6}},
    )
    assert r3.status_code == 200
    assert "text/event-stream" in r3.headers["content-type"]
    events = [
        json.loads(line[6:])
        for line in r3.text.splitlines()
        if line.startswith("data: ")
    ]
    assert any("delta" in e for e in events)
    assert any(e.get("done") is True and "response" in e for e in events)


def test_capabilities_preview_distributions_recommendations_and_cleaning_metadata(monkeypatch):
    client = _client(monkeypatch)

    cap = client.get("/api/v1/capabilities")
    assert cap.status_code == 200
    cj = cap.json()
    assert ".csv" in cj["supported_file_formats"]
    assert any(c["id"] == "distributions" for c in cj["capabilities"])

    prev = client.post(
        "/api/v1/preview",
        files={"file": ("data.csv", SAMPLE_CSV, "text/csv")},
        data={"page": "1", "page_size": "3"},
    )
    assert prev.status_code == 200
    pj = prev.json()
    assert pj["total_rows"] == 6
    assert len(pj["rows"]) == 3
    assert pj["has_next"] is True
    assert pj["column_names"] == ["order_date", "region", "amount", "qty"]

    dist = client.post(
        "/api/v1/distributions",
        files={"file": ("data.csv", SAMPLE_CSV, "text/csv")},
        data={"request_str": json.dumps({"bins": 4})},
    )
    assert dist.status_code == 200
    dj = dist.json()
    assert any(d["column"] == "amount" and len(d["bins"]) == 4 for d in dj["numeric"])
    assert any(d["column"] == "region" for d in dj["categorical"])

    rec = client.post(
        "/api/v1/recommendations",
        files={"file": ("data.csv", SAMPLE_CSV, "text/csv")},
    )
    assert rec.status_code == 200
    rj = rec.json()
    assert "amount" in rj["column_roles"]["numeric"]
    assert any(op["capability_id"] == "correlation" for op in rj["recommended_operations"])

    ce = client.post(
        "/api/v1/cleaning/execute",
        files={"file": ("data.csv", SAMPLE_CSV, "text/csv")},
        data={"request_str": json.dumps({"operations": [{"operation": "remove_duplicates"}]})},
    )
    assert ce.status_code == 200
    meta = json.loads(ce.headers["x-cleaning-metadata"])
    assert meta["rows_before"] == 6
    assert meta["rows_after"] == 5
    assert meta["rows_removed"] == 1


def test_automl_predict_and_validate_artifact(monkeypatch, tmp_path):
    import joblib
    from sklearn.linear_model import LogisticRegression
    import pandas as pd
    from services import automl_service

    exp_id = "exp-pred-1"
    thread_id = "thr-pred-1"
    final_dir = tmp_path / exp_id / "artifacts" / "final_model"
    final_dir.mkdir(parents=True)

    df = pd.DataFrame({"x1": [0.0, 1.0, 2.0, 3.0], "x2": [1.0, 0.0, 1.0, 0.0]})
    y = [0, 0, 1, 1]
    clf = LogisticRegression().fit(df, y)
    joblib.dump(clf, final_dir / "model.pkl")
    (final_dir / "manifest.json").write_text(
        json.dumps({
            "model_id": "m1",
            "algorithm": "logistic_regression",
            "task_type": "classification",
            "target_column": "target",
            "selected_features": ["x1", "x2"],
        }),
        encoding="utf-8",
    )
    (final_dir / "model_config.json").write_text(
        json.dumps({
            "model_id": "m1",
            "algorithm": "logistic_regression",
            "task_type": "classification",
            "target_column": "target",
            "selected_features": ["x1", "x2"],
        }),
        encoding="utf-8",
    )

    monkeypatch.setattr(
        automl_service,
        "get_experiment_snapshot",
        lambda _tid: {"experiment_id": exp_id, "thread_id": thread_id},
    )
    patched = settings_mod.settings.__class__(**{**settings_mod.settings.__dict__, "output_dir": str(tmp_path)})
    monkeypatch.setattr(automl_service, "settings", patched)

    client = _client(monkeypatch)
    val = client.post(f"/api/v1/automl/experiments/{thread_id}/validate-artifact")
    assert val.status_code == 200
    assert val.json()["valid"] is True

    pred = client.post(
        f"/api/v1/automl/experiments/{thread_id}/predict",
        json={"records": [{"x1": 0.1, "x2": 0.9}, {"x1": 2.9, "x2": 0.1}]},
    )
    assert pred.status_code == 200
    pj = pred.json()
    assert pj["count"] == 2
    assert len(pj["predictions"]) == 2
    assert len(pj["probabilities"]) == 2


def test_automl_path_traversal_and_missing_thread(monkeypatch):
    client = _client(monkeypatch)
    r_bad = client.get("/api/v1/automl/experiments/..%2F..%2Fetc/status")
    assert r_bad.status_code in {400, 404}

    r_missing = client.get("/api/v1/automl/experiments/nonexistent-thread-xyz/status")
    assert r_missing.status_code == 404
