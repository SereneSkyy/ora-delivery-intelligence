"""Score tasks with a trained model bundle.

Training uses this to store predictions for the tasks that were open at the time, and the
dashboard uses it to score tasks created *after* training, so a new task gets a model score
instead of silently falling back to the rule set.
"""

import logging
import threading
import uuid
from collections import OrderedDict
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from app.core.config import get_settings
from app.db.models import ModelRun, Task
from app.ml.explain import explain
from app.ml.features import task_features
from app.services.risk import Histories

logger = logging.getLogger("ora_di.ml")

_CACHE_SIZE = 8
_cache: OrderedDict[uuid.UUID, dict] = OrderedDict()
_lock = threading.Lock()


def _artifact_path(run: ModelRun) -> Path | None:
    """The run's model file, only if it is inside the configured models folder."""
    root = get_settings().models_dir
    path = Path(run.artifact_path).resolve()
    if root != path.parent and root not in path.parents:
        logger.warning("Ignoring model file outside the models folder: %s", path)
        return None
    return path if path.is_file() else None


def load_bundle(run: ModelRun) -> dict | None:
    """Load (and cache) a run's model bundle; None if its file is missing.

    joblib files are pickles, so only files written by this application into the private
    models folder are ever loaded.
    """
    with _lock:
        if run.id in _cache:
            _cache.move_to_end(run.id)
            return _cache[run.id]
    path = _artifact_path(run)
    if path is None:
        return None
    from joblib import load

    # Unpickling is safe here: our own artifact, from a folder only the app writes.
    bundle = load(path)  # nosec B301
    with _lock:
        _cache[run.id] = bundle
        while len(_cache) > _CACHE_SIZE:
            _cache.popitem(last=False)
    return bundle


def forget_bundle(run_id: uuid.UUID) -> None:
    with _lock:
        _cache.pop(run_id, None)


def positive_column(classifier) -> int:
    return list(classifier.classes_).index(1)


def predict_tasks(
    bundle: dict,
    tasks: Sequence[Task],
    histories: Histories,
    *,
    as_of: datetime,
) -> list[dict]:
    """Overrun probability (0..100), predicted effort and SHAP reasons for each task."""
    if not tasks:
        return []
    from shap import TreeExplainer

    vectorizer, classifier, regressor = (
        bundle["vectorizer"],
        bundle["classifier"],
        bundle["regressor"],
    )
    records = [task_features(t, histories.get(t.module_id, []), as_of=as_of) for t in tasks]
    matrix = vectorizer.transform(records)
    probabilities = classifier.predict_proba(matrix)[:, positive_column(classifier)]
    effort = regressor.predict(matrix)
    values = TreeExplainer(classifier).shap_values(matrix)
    if isinstance(values, list):
        values = values[-1]
    elif getattr(values, "ndim", 0) == 3:
        values = values[:, :, -1]
    names = vectorizer.get_feature_names_out().tolist()
    return [
        {
            "probability": round(float(probabilities[i]) * 100, 2),
            "predicted_effort_hours": max(0.0, round(float(effort[i]), 2)),
            "reasons": explain(records[i], values[i], names),
        }
        for i in range(len(tasks))
    ]
