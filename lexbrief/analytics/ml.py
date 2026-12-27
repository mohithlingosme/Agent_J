"""Temporal ML evaluation and advisory predictions (spec §14.7–14.8, §14.10; FR-063, FR-064, FR-065).

Pure standard library, deterministic, no network. What the module enforces:

* **Chronological splits only.** :func:`chronological_split` sorts by day and cuts
  train → validation → test; there is no random split anywhere.
* **Leakage checks.** A feature that is a future outcome (views, saves, clicks, cost, …)
  is refused with ``code='leakage'``; the split is checked for temporal order and
  overlap; the target cannot be a feature. A model that fails any check is not trained.
* **Simple baselines.** The mean baseline is always computed next to the fitted model
  and reported with MAE and SMAPE on the same test rows.
* **Every prediction carries its provenance.** Confidence, sample size, model key and
  version, the features used, and an explanation that states the confidence formula.
* **Owner governance.** Activation and rollback require ``actor='owner'``; the previous
  active model of the same key is retired (or marked ``rolled_back``).
* **Advisory only.** Nothing here writes to brand facts, legal-risk policy, approval
  state or the API budget — the regression test asserts those tables are unchanged.
"""

from __future__ import annotations

import json
import math
import sqlite3
from typing import Any, Mapping, Sequence

from lexbrief.storage.migrations import deterministic_id
from lexbrief.sysinfo import utc_now

MIN_ROWS = 5
MODEL_TYPES: tuple[str, ...] = ("mean_baseline", "ridge_regression")
CONFIDENCE_SHRINK = 20.0

#: Features allowed in a temporal model (all knowable before publication).
ALLOWED_FEATURES: frozenset[str] = frozenset(
    {
        "freshness_hours",
        "source_count",
        "primary_source_strength",
        "novelty",
        "significance",
        "published_hour",
        "research_complexity_score",
        "content_length",
    }
)

#: Future-derived quantities that would leak the outcome into the features.
FORBIDDEN_FEATURES: frozenset[str] = frozenset(
    {
        "views",
        "impressions",
        "clicks",
        "ctr",
        "position",
        "saves",
        "shares",
        "likes",
        "comments",
        "reach",
        "subscribers_gained",
        "minutes_watched",
        "average_view_duration_seconds",
        "engagement",
        "engagement_rate",
        "cost",
        "cost_inr",
        "conversions",
        "revenue",
        "target",
        "outcome",
        "result",
    }
)


class MLError(RuntimeError):
    """An ML operation was refused; ``code`` names why."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _dumps(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)


def _loads(text: Any, fallback: Any) -> Any:
    if isinstance(text, (dict, list)):
        return text
    if not isinstance(text, str) or not text:
        return fallback
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return fallback


# ------------------------------------------------------------------ chronological split


def chronological_split(
    rows: Sequence[Mapping[str, Any]],
    *,
    train_fraction: float = 0.6,
    validation_fraction: float = 0.2,
) -> dict[str, Any]:
    """Sort by ``day`` and cut train/validation/test in time order (no shuffling)."""
    data = list(rows)
    if len(data) < MIN_ROWS:
        raise MLError("insufficient_sample", f"need at least {MIN_ROWS} rows, got {len(data)}")
    for index, row in enumerate(data):
        if not isinstance(row, Mapping) or not str(row.get("day") or "").strip():
            raise MLError("day_required", f"row {index} has no 'day'; temporal order is required")
    indexed = [dict(row, _row_index=index) for index, row in enumerate(data)]
    ordered = sorted(indexed, key=lambda item: (str(item["day"]), int(item["_row_index"])))
    n = len(ordered)
    n_train = max(1, int(n * float(train_fraction)))
    n_val = max(1, int(n * float(validation_fraction)))
    while n_train + n_val > n - 1:
        if n_val > 1:
            n_val -= 1
        elif n_train > 1:
            n_train -= 1
        else:  # pragma: no cover - MIN_ROWS guarantees room
            raise MLError("insufficient_sample", "not enough rows for three non-empty splits")
    train = ordered[:n_train]
    validation = ordered[n_train : n_train + n_val]
    test = ordered[n_train + n_val :]

    def span(slice_rows: Sequence[Mapping[str, Any]]) -> tuple[str, str]:
        if not slice_rows:
            return "", ""
        return str(slice_rows[0]["day"]), str(slice_rows[-1]["day"])

    train_start, train_end = span(train)
    val_start, val_end = span(validation)
    test_start, test_end = span(test)
    return {
        "policy": "chronological",
        "train": train,
        "validation": validation,
        "test": test,
        "sizes": {"train": len(train), "validation": len(validation), "test": len(test)},
        "bounds": {
            "train_start": train_start,
            "train_end": train_end,
            "validation_start": val_start,
            "validation_end": val_end,
            "test_start": test_start,
            "test_end": test_end,
        },
    }


def split_checks(split: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Temporal-order and overlap checks over a split."""
    train = list(split.get("train") or [])
    validation = list(split.get("validation") or [])
    test = list(split.get("test") or [])
    checks: list[dict[str, Any]] = []

    def days(slice_rows: Sequence[Mapping[str, Any]]) -> list[str]:
        return [str(row.get("day")) for row in slice_rows]

    ordered_ok = True
    for left, right in ((train, validation), (validation, test)):
        if left and right and max(days(left)) > min(days(right)):
            ordered_ok = False
    checks.append(
        {
            "name": "chronological_order",
            "passed": ordered_ok,
            "detail": "max(train) <= min(validation) and max(validation) <= min(test)",
        }
    )
    indices = [int(row.get("_row_index", -1)) for row in train + validation + test]
    unique = len(indices) == len(set(indices)) and all(index >= 0 for index in indices)
    checks.append(
        {
            "name": "no_overlap",
            "passed": unique,
            "detail": f"{len(indices)} rows, {len(set(indices))} distinct row indices",
        }
    )
    before = bool(train and test and str(train[-1]["day"]) <= str(test[0]["day"]))
    checks.append(
        {
            "name": "train_precedes_test",
            "passed": before,
            "detail": "the last training day is not after the first test day",
        }
    )
    non_empty = bool(train and validation and test)
    checks.append(
        {
            "name": "all_splits_non_empty",
            "passed": non_empty,
            "detail": f"sizes {len(train)}/{len(validation)}/{len(test)}",
        }
    )
    return checks


def leakage_checks(
    feature_names: Sequence[str],
    split: Mapping[str, Any],
    target: str,
) -> list[dict[str, Any]]:
    """Every leakage rule of §14.8 as a named pass/fail check."""
    names = [str(name) for name in feature_names]
    checks: list[dict[str, Any]] = []
    checks.append(
        {
            "name": "target_not_in_features",
            "passed": str(target) not in names,
            "detail": f"target={target!r}",
        }
    )
    forbidden = sorted(set(names) & FORBIDDEN_FEATURES)
    checks.append(
        {
            "name": "no_future_metrics_in_features",
            "passed": not forbidden,
            "detail": f"forbidden features present: {forbidden}" if forbidden else "none present",
        }
    )
    unknown = sorted(set(names) - ALLOWED_FEATURES)
    checks.append(
        {
            "name": "features_allowlisted",
            "passed": not unknown and bool(names),
            "detail": f"not allow-listed: {unknown}" if unknown else f"{len(names)} features",
        }
    )
    checks.extend(split_checks(split))
    return checks


# ------------------------------------------------------------------------ linear algebra


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _std(values: Sequence[float], mean: float | None = None) -> float:
    if not values:
        return 0.0
    center = _mean(values) if mean is None else mean
    variance = sum((value - center) ** 2 for value in values) / len(values)
    return math.sqrt(variance)


def _solve(matrix: list[list[float]], vector: list[float]) -> list[float]:
    """Gaussian elimination with partial pivoting (small dense systems only)."""
    size = len(matrix)
    work = [row[:] + [vector[index]] for index, row in enumerate(matrix)]
    for column in range(size):
        pivot = max(range(column, size), key=lambda r: abs(work[r][column]))
        if abs(work[pivot][column]) < 1e-12:
            work[pivot][column] = 1e-12
        work[column], work[pivot] = work[pivot], work[column]
        factor = work[column][column]
        for j in range(column, size + 1):
            work[column][j] /= factor
        for row in range(size):
            if row == column:
                continue
            ratio = work[row][column]
            if ratio == 0.0:
                continue
            for j in range(column, size + 1):
                work[row][j] -= ratio * work[column][j]
    return [work[index][size] for index in range(size)]


def _fit_mean_baseline(rows: Sequence[Mapping[str, Any]], target: str) -> dict[str, Any]:
    ys = [float(row["target"]) for row in rows]
    center = _mean(ys)
    residual_std = _std(ys, center)
    return {"mean": center, "residual_std": residual_std, "n": len(ys)}


def _fit_ridge(
    rows: Sequence[Mapping[str, Any]],
    feature_schema: Sequence[str],
    target: str,
    *,
    alpha: float = 1.0,
) -> dict[str, Any]:
    features = list(feature_schema)
    ys = [float(row["target"]) for row in rows]
    ys_mean = _mean(ys)
    columns: list[list[float]] = []
    means: list[float] = []
    scales: list[float] = []
    for name in features:
        column = []
        for row in rows:
            payload = row.get("features") or {}
            column.append(float(payload[name]))
        center = _mean(column)
        scale = _std(column, center)
        means.append(center)
        scales.append(scale if scale > 1e-12 else 1.0)
        columns.append(column)
    size = len(features)
    xtx = [[0.0] * size for _ in range(size)]
    xty = [0.0] * size
    for index, row in enumerate(rows):
        centered = [
            (columns[j][index] - means[j]) / scales[j] for j in range(size)
        ]
        centered_y = ys[index] - ys_mean
        for a in range(size):
            xty[a] += centered[a] * centered_y
            for b in range(size):
                xtx[a][b] += centered[a] * centered[b]
    for a in range(size):
        xtx[a][a] += float(alpha)
    weights = _solve(xtx, xty)
    predictions = [
        ys_mean
        + sum(
            weights[j] * ((columns[j][index] - means[j]) / scales[j]) for j in range(size)
        )
        for index in range(len(rows))
    ]
    residuals = [ys[index] - predictions[index] for index in range(len(rows))]
    return {
        "feature_schema": features,
        "means": means,
        "scales": scales,
        "weights": weights,
        "intercept": ys_mean,
        "alpha": float(alpha),
        "residual_std": _std(residuals),
        "n": len(ys),
    }


def _predict_with(model: Mapping[str, Any], features: Mapping[str, Any]) -> float:
    kind = str(model.get("model_type") or "ridge_regression")
    if kind == "mean_baseline":
        return float(model["baseline"]["mean"]) if "baseline" in model else float(model["mean"])
    schema = list(model.get("feature_schema") or [])
    baseline = model.get("baseline") or {}
    means = list(baseline.get("means") or [])
    scales = list(baseline.get("scales") or [])
    weights = list(baseline.get("weights") or [])
    intercept = float(baseline.get("intercept", 0.0))
    if not schema:
        raise MLError("model_not_fitted", "model has no feature schema")
    total = intercept
    for index, name in enumerate(schema):
        if name not in features:
            raise MLError("missing_feature", f"prediction features lack {name!r}")
        try:
            value = float(features[name])
        except (TypeError, ValueError) as exc:
            raise MLError("bad_feature", f"feature {name!r} is not numeric") from exc
        total += float(weights[index]) * ((value - float(means[index])) / float(scales[index]))
    return total


# ----------------------------------------------------------------------------- metrics


def mae(actual: Sequence[float], predicted: Sequence[float]) -> float | None:
    if not actual or len(actual) != len(predicted):
        return None
    return round(sum(abs(float(a) - float(p)) for a, p in zip(actual, predicted)) / len(actual), 4)


def smape(actual: Sequence[float], predicted: Sequence[float]) -> float | None:
    """Symmetric mean absolute percentage error in percent; zero/zero pair counts as 0."""
    if not actual or len(actual) != len(predicted):
        return None
    total = 0.0
    for a, p in zip(actual, predicted):
        a, p = float(a), float(p)
        denominator = abs(a) + abs(p)
        total += 0.0 if denominator == 0 else 2.0 * abs(a - p) / denominator
    return round(total / len(actual) * 100.0, 4)


def precision_recall(
    actual: Sequence[bool], scores: Sequence[float], *, threshold: float = 0.5
) -> dict[str, Any]:
    if not actual or len(actual) != len(scores):
        raise MLError("bad_vectors", "precision_recall needs equally sized vectors")
    tp = fp = fn = tn = 0
    for label, score in zip(actual, scores):
        predicted = float(score) >= float(threshold)
        if predicted and label:
            tp += 1
        elif predicted and not label:
            fp += 1
        elif not predicted and label:
            fn += 1
        else:
            tn += 1
    precision = tp / (tp + fp) if (tp + fp) else None
    recall = tp / (tp + fn) if (tp + fn) else None
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "precision": round(precision, 4) if precision is not None else None,
        "recall": round(recall, 4) if recall is not None else None,
    }


def calibration(
    actual: Sequence[bool], probabilities: Sequence[float], *, bins: int = 5
) -> dict[str, Any]:
    """Binned calibration table: mean predicted probability vs observed frequency."""
    if not actual or len(actual) != len(probabilities):
        raise MLError("bad_vectors", "calibration needs equally sized vectors")
    count = max(1, int(bins))
    buckets: list[dict[str, Any]] = [
        {"lower": i / count, "upper": (i + 1) / count, "n": 0, "sum_p": 0.0, "positives": 0}
        for i in range(count)
    ]
    for label, probability in zip(actual, probabilities):
        p = max(0.0, min(1.0, float(probability)))
        index = min(count - 1, int(p * count))
        buckets[index]["n"] += 1
        buckets[index]["sum_p"] += p
        buckets[index]["positives"] += 1 if label else 0
    rows = []
    weighted_gap = 0.0
    for bucket in buckets:
        n = bucket["n"]
        mean_predicted = round(bucket["sum_p"] / n, 4) if n else None
        observed = round(bucket["positives"] / n, 4) if n else None
        if n and mean_predicted is not None and observed is not None:
            weighted_gap += (n / len(actual)) * abs(mean_predicted - observed)
        rows.append(
            {
                "lower": bucket["lower"],
                "upper": bucket["upper"],
                "n": n,
                "mean_predicted": mean_predicted,
                "observed": observed,
            }
        )
    return {"bins": rows, "ece": round(weighted_gap, 4), "n": len(actual)}


def ndcg_at_k(
    ranked_ids: Sequence[str], relevance: Mapping[str, float], *, k: int = 3
) -> float:
    """Normalised discounted cumulative gain for one ranked list."""
    top = list(ranked_ids)[: max(0, int(k))]
    if not top:
        return 0.0
    dcg = sum(
        float(relevance.get(str(item), 0.0)) / math.log2(position + 2)
        for position, item in enumerate(top)
    )
    ideal = sorted((float(value) for value in relevance.values()), reverse=True)[: len(top)]
    idcg = sum(value / math.log2(position + 2) for position, value in enumerate(ideal))
    if idcg <= 0:
        return 0.0
    return round(dcg / idcg, 4)


def mean_ndcg(
    queries: Sequence[tuple[Sequence[str], Mapping[str, float]]], *, k: int = 3
) -> float | None:
    if not queries:
        return None
    return round(sum(ndcg_at_k(ranked, relevance, k=k) for ranked, relevance in queries) / len(queries), 4)


# ------------------------------------------------------------------- model registry


def _hydrate_model(row: sqlite3.Row | Mapping[str, Any]) -> dict[str, Any]:
    data = dict(row)
    data["feature_schema"] = _loads(data.get("feature_schema_json"), [])
    data["baseline"] = _loads(data.get("baseline_json"), {})
    data["metrics"] = _loads(data.get("metrics_json"), {})
    return data


def _hydrate_evaluation(row: sqlite3.Row | Mapping[str, Any]) -> dict[str, Any]:
    data = dict(row)
    data["leakage_checks"] = _loads(data.get("leakage_checks_json"), [])
    data["metrics"] = _loads(data.get("metrics_json"), {})
    data["passed"] = bool(data.get("passed"))
    return data


def _hydrate_prediction(row: sqlite3.Row | Mapping[str, Any]) -> dict[str, Any]:
    data = dict(row)
    data["value"] = _loads(data.get("value_json"), {})
    data["features"] = _loads(data.get("features_json"), {})
    return data


def get_model(conn: sqlite3.Connection, model_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM ml_models WHERE model_id = ?", (str(model_id or ""),)).fetchone()
    return _hydrate_model(row) if row is not None else None


def list_models(conn: sqlite3.Connection, *, model_key: str = "") -> list[dict[str, Any]]:
    if model_key:
        rows = conn.execute(
            "SELECT * FROM ml_models WHERE model_key = ? ORDER BY version", (str(model_key),)
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM ml_models ORDER BY model_key, version").fetchall()
    return [_hydrate_model(row) for row in rows]


def get_evaluation(conn: sqlite3.Connection, model_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM ml_evaluations WHERE model_id = ? ORDER BY created_at DESC LIMIT 1",
        (str(model_id or ""),),
    ).fetchone()
    return _hydrate_evaluation(row) if row is not None else None


def list_evaluations(conn: sqlite3.Connection, *, model_id: str = "") -> list[dict[str, Any]]:
    if model_id:
        rows = conn.execute(
            "SELECT * FROM ml_evaluations WHERE model_id = ? ORDER BY created_at", (str(model_id),)
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM ml_evaluations ORDER BY model_id, created_at").fetchall()
    return [_hydrate_evaluation(row) for row in rows]


def train_model(
    conn: sqlite3.Connection,
    *,
    model_key: str,
    target: str,
    rows: Sequence[Mapping[str, Any]],
    model_type: str = "ridge_regression",
    feature_schema: Sequence[str] | None = None,
    alpha: float = 1.0,
    training_dataset_version: str = "",
    version: int | None = None,
    notes: str = "",
    now: str | None = None,
) -> dict[str, Any]:
    """Train with a chronological split, run leakage checks, fit, evaluate and store a candidate."""
    key = str(model_key or "").strip()
    label = str(target or "").strip()
    if not key:
        raise MLError("model_key_required", "train_model needs a model_key")
    if not label:
        raise MLError("target_required", "train_model needs a target metric name")
    kind = str(model_type or "ridge_regression")
    if kind not in MODEL_TYPES:
        raise MLError("unknown_model_type", f"model_type must be one of {MODEL_TYPES}")
    data = [dict(row) for row in rows]
    if feature_schema is None:
        names: set[str] = set()
        for row in data:
            payload = row.get("features")
            if not isinstance(payload, Mapping) or not payload:
                raise MLError("features_required", "every training row needs a non-empty features mapping")
            names.update(str(name) for name in payload)
        schema = sorted(names)
    else:
        schema = [str(name) for name in feature_schema]
    for row in data:
        payload = row.get("features")
        if not isinstance(payload, Mapping) or any(name not in payload for name in schema):
            raise MLError("missing_feature", "every training row must carry every feature in the schema")
        if "target" not in row:
            raise MLError("target_required", "every training row needs a numeric 'target'")
        try:
            float(row["target"])
        except (TypeError, ValueError) as exc:
            raise MLError("bad_target", "target values must be numeric") from exc
    split = chronological_split(data)
    checks = leakage_checks(schema, split, label)
    failed = [check["name"] for check in checks if not check["passed"]]
    if failed:
        raise MLError("leakage", f"leakage checks failed: {failed}")

    def fit(subset: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        if kind == "mean_baseline":
            fitted = _fit_mean_baseline(subset, label)
            fitted["model_type"] = "mean_baseline"
            fitted["feature_schema"] = []
            return fitted
        fitted = _fit_ridge(subset, schema, label, alpha=alpha)
        fitted["model_type"] = "ridge_regression"
        return fitted

    def score_rows(
        model: dict[str, Any], subset: Sequence[Mapping[str, Any]], model_kind: str
    ) -> dict[str, Any]:
        actual = [float(row["target"]) for row in subset]
        if model_kind == "mean_baseline":
            predicted = [float(model["mean"]) for _ in subset]
        else:
            predicted = [
                _predict_with(
                    {"model_type": "ridge_regression", "feature_schema": schema, "baseline": model},
                    row.get("features") or {},
                )
                for row in subset
            ]
        return {
            "n": len(subset),
            "mae": mae(actual, predicted),
            "smape": smape(actual, predicted),
        }

    train_rows = split["train"]
    validation_rows = split["validation"]
    test_rows = split["test"]
    train_model_fit = fit(train_rows)
    validation_metrics = score_rows(train_model_fit, validation_rows, kind)
    baseline_fit = _fit_mean_baseline(train_rows, label)
    validation_baseline = score_rows(baseline_fit, validation_rows, "mean_baseline")
    final_rows = list(train_rows) + list(validation_rows)
    final_fit = fit(final_rows)
    test_metrics = score_rows(final_fit, test_rows, kind)
    final_baseline = _fit_mean_baseline(final_rows, label)
    test_baseline = score_rows(final_baseline, test_rows, "mean_baseline")

    feature_means = {
        name: round(_mean([float((row.get("features") or {})[name]) for row in final_rows]), 6)
        for name in schema
    }
    feature_stds = {
        name: round(
            _std(
                [float((row.get("features") or {})[name]) for row in final_rows],
                feature_means[name],
            ),
            6,
        )
        for name in schema
    }
    baseline_payload = dict(final_fit)
    baseline_payload["feature_means"] = feature_means
    baseline_payload["feature_stds"] = feature_stds
    metrics_payload = {
        "validation": validation_metrics,
        "validation_baseline": validation_baseline,
        "test": test_metrics,
        "test_baseline": test_baseline,
        "mae": test_metrics["mae"],
        "smape": test_metrics["smape"],
        "baseline_mae": test_baseline["mae"],
        "baseline_smape": test_baseline["smape"],
        "improvement_mae": (
            round(float(test_baseline["mae"]) - float(test_metrics["mae"]), 4)
            if test_metrics["mae"] is not None and test_baseline["mae"] is not None
            else None
        ),
    }
    stamp = now or utc_now()
    if version is None:
        row = conn.execute(
            "SELECT MAX(version) AS top FROM ml_models WHERE model_key = ?", (key,)
        ).fetchone()
        version = int(row["top"] or 0) + 1 if row is not None else 1
    number = int(version)
    model_id = deterministic_id("mdl", key, number)
    bounds = split["bounds"]
    try:
        conn.execute(
            """
            INSERT INTO ml_models (
                model_id, model_key, version, model_type, target, feature_schema_json,
                training_dataset_version, baseline_json, metrics_json,
                train_start, train_end, validation_start, validation_end, test_start, test_end,
                sample_size, status, created_at, activated_at, notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'candidate', ?, '', ?)
            """,
            (
                model_id,
                key,
                number,
                kind,
                label,
                _dumps(schema if kind == "ridge_regression" else []),
                str(training_dataset_version or "").strip(),
                _dumps(baseline_payload),
                _dumps(metrics_payload),
                bounds["train_start"],
                bounds["train_end"],
                bounds["validation_start"],
                bounds["validation_end"],
                bounds["test_start"],
                bounds["test_end"],
                len(data),
                stamp,
                str(notes or "").strip(),
            ),
        )
    except sqlite3.IntegrityError as exc:
        raise MLError("duplicate_model", f"model {key} version {number} already exists") from exc
    evaluation_id = deterministic_id("evl", model_id)
    conn.execute(
        """
        INSERT INTO ml_evaluations (
            evaluation_id, model_id, split_policy, leakage_checks_json, metrics_json, passed, created_at
        ) VALUES (?, ?, 'chronological', ?, ?, 1, ?)
        """,
        (evaluation_id, model_id, _dumps(checks), _dumps(metrics_payload), stamp),
    )
    conn.commit()
    model = get_model(conn, model_id)
    evaluation = get_evaluation(conn, model_id)
    return {"model": model, "evaluation": evaluation, "leakage_checks": checks, "split": {"sizes": split["sizes"], "bounds": bounds}}


def activate_model(conn: sqlite3.Connection, model_id: str, *, actor: str = "") -> dict[str, Any]:
    """Owner-only activation; any previously active model of the same key is retired."""
    if str(actor or "").strip().lower() != "owner":
        raise MLError("owner_approval_required", "activating a model requires actor='owner'")
    model = get_model(conn, model_id)
    if model is None:
        raise MLError("unknown_model", f"no model {model_id!r}")
    stamp = utc_now()
    conn.execute(
        "UPDATE ml_models SET status = 'retired' WHERE model_key = ? AND status = 'active' AND model_id <> ?",
        (model["model_key"], model_id),
    )
    conn.execute(
        "UPDATE ml_models SET status = 'active', activated_at = ? WHERE model_id = ?",
        (stamp, model_id),
    )
    conn.commit()
    return get_model(conn, model_id)


def rollback_model(
    conn: sqlite3.Connection, model_key: str, to_version: int, *, actor: str = ""
) -> dict[str, Any]:
    """Owner-only rollback to a previous version of the same model key."""
    if str(actor or "").strip().lower() != "owner":
        raise MLError("owner_approval_required", "rolling back a model requires actor='owner'")
    key = str(model_key or "").strip()
    row = conn.execute(
        "SELECT * FROM ml_models WHERE model_key = ? AND version = ?", (key, int(to_version))
    ).fetchone()
    if row is None:
        raise MLError("unknown_model", f"no model {key!r} version {to_version}")
    target = _hydrate_model(row)
    stamp = utc_now()
    conn.execute(
        "UPDATE ml_models SET status = 'rolled_back' WHERE model_key = ? AND status = 'active' AND model_id <> ?",
        (key, target["model_id"]),
    )
    conn.execute(
        "UPDATE ml_models SET status = 'active', activated_at = ? WHERE model_id = ?",
        (stamp, target["model_id"]),
    )
    conn.commit()
    return get_model(conn, target["model_id"])


def predict(
    conn: sqlite3.Connection,
    model_id: str,
    features: Mapping[str, Any],
    *,
    subject_id: str = "",
    prediction_type: str = "expected_value",
    predicted_at: str = "",
    explanation: str = "",
    now: str | None = None,
) -> dict[str, Any]:
    """Predict with the active model; store value, interval, confidence, sample size, version."""
    model = get_model(conn, model_id)
    if model is None:
        raise MLError("unknown_model", f"no model {model_id!r}")
    if model["status"] != "active":
        raise MLError(
            "model_not_active",
            f"model {model['model_key']} v{model['version']} is {model['status']}, not active",
        )
    if not isinstance(features, Mapping):
        raise MLError("bad_features", "prediction features must be a mapping")
    payload = dict(features)
    value = _predict_with(model, payload)
    baseline = model.get("baseline") or {}
    residual_std = float(baseline.get("residual_std") or 0.0)
    sample_n = int(model.get("sample_size") or 0)
    means = baseline.get("feature_means") or {}
    stds = baseline.get("feature_stds") or {}
    out_of_range = False
    for name in model.get("feature_schema") or []:
        center = means.get(name)
        spread = stds.get(name)
        if center is None or not spread:
            continue
        if abs(float(payload[name]) - float(center)) > 3.0 * float(spread):
            out_of_range = True
    confidence = round(sample_n / (sample_n + CONFIDENCE_SHRINK), 4) if sample_n > 0 else 0.0
    if out_of_range:
        confidence = round(confidence * 0.5, 4)
    confidence = max(0.0, min(1.0, confidence))
    stamp = predicted_at or now or utc_now()
    ident = deterministic_id(
        "mpr", model_id, subject_id, prediction_type, stamp, _dumps(payload)
    )
    note = (
        f"{model['model_type']} {model['model_key']} v{model['version']} trained on n={sample_n}; "
        f"confidence = n/(n+{int(CONFIDENCE_SHRINK):d})"
        + (" halved: a feature is >3 sd from training" if out_of_range else "")
        + (f"; {explanation}" if explanation else "")
    )
    interval_low = round(value - 1.96 * residual_std, 4)
    interval_high = round(value + 1.96 * residual_std, 4)
    try:
        conn.execute(
            """
            INSERT INTO ml_predictions (
                prediction_id, model_id, model_key, model_version, prediction_type,
                subject_id, predicted_at, value_json, confidence, sample_size,
                features_json, explanation, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                ident,
                model_id,
                model["model_key"],
                int(model["version"]),
                str(prediction_type or "expected_value"),
                str(subject_id or ""),
                stamp,
                _dumps(
                    {
                        "point": round(value, 4),
                        "interval_low": interval_low,
                        "interval_high": interval_high,
                    }
                ),
                confidence,
                sample_n,
                _dumps(payload),
                note,
                now or utc_now(),
            ),
        )
    except sqlite3.IntegrityError as exc:
        raise MLError("duplicate_prediction", f"prediction {ident} already exists") from exc
    conn.commit()
    row = conn.execute("SELECT * FROM ml_predictions WHERE prediction_id = ?", (ident,)).fetchone()
    return _hydrate_prediction(row)


def list_predictions(
    conn: sqlite3.Connection, *, model_id: str = "", model_key: str = "", limit: int = 200
) -> list[dict[str, Any]]:
    clauses = ["1 = 1"]
    params: list[Any] = []
    if model_id:
        clauses.append("model_id = ?")
        params.append(str(model_id))
    if model_key:
        clauses.append("model_key = ?")
        params.append(str(model_key))
    params.append(max(1, int(limit)))
    rows = conn.execute(
        f"SELECT * FROM ml_predictions WHERE {' AND '.join(clauses)} "
        "ORDER BY predicted_at, prediction_id LIMIT ?",
        tuple(params),
    ).fetchall()
    return [_hydrate_prediction(row) for row in rows]


def drift_report(conn: sqlite3.Connection, model_key: str, *, limit: int = 200) -> dict[str, Any]:
    """Compare recent prediction feature means with the training means (|z| > 2 flags drift)."""
    key = str(model_key or "").strip()
    active_row = conn.execute(
        "SELECT * FROM ml_models WHERE model_key = ? AND status = 'active' ORDER BY version DESC LIMIT 1",
        (key,),
    ).fetchone()
    if active_row is None:
        raise MLError("unknown_model", f"no active model for {key!r}")
    model = _hydrate_model(active_row)
    baseline = model.get("baseline") or {}
    means = baseline.get("feature_means") or {}
    stds = baseline.get("feature_stds") or {}
    predictions = [
        item for item in list_predictions(conn, model_key=key, limit=limit) if item["features"]
    ]
    features: dict[str, dict[str, Any]] = {}
    drifted: list[str] = []
    for name in model.get("feature_schema") or []:
        values = [
            float(item["features"][name])
            for item in predictions
            if isinstance(item["features"], Mapping) and name in item["features"]
        ]
        if not values or name not in means:
            features[name] = {
                "train_mean": means.get(name),
                "recent_mean": None,
                "shift_z": None,
                "drifted": False,
                "n": len(values),
            }
            continue
        recent = _mean(values)
        spread = float(stds.get(name) or 0.0)
        shift = abs(recent - float(means[name])) / spread if spread > 1e-12 else 0.0
        is_drift = shift > 2.0
        if is_drift:
            drifted.append(name)
        features[name] = {
            "train_mean": round(float(means[name]), 6),
            "recent_mean": round(recent, 6),
            "shift_z": round(shift, 4),
            "drifted": is_drift,
            "n": len(values),
        }
    return {
        "model_key": key,
        "model_version": model["version"],
        "predictions": len(predictions),
        "features": features,
        "drifted_features": drifted,
    }
