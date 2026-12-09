import numpy as np

from app.config import get_model_config
from app.schemas.analysis import DenseNetAnalyzeResponse, PathologyPrediction
from app.services.model_loader import DenseNetModelBundle


def run_prediction(bundle: DenseNetModelBundle, preprocessed_batch: np.ndarray) -> DenseNetAnalyzeResponse:
    cfg = get_model_config()
    class_names: list[str] = cfg["class_names"]
    thresholds: list[float] = cfg["best_thresholds"]

    logits = bundle.model.predict(preprocessed_batch, verbose=0)[0]
    probs = [float(p) for p in logits]

    all_predictions = [
        PathologyPrediction(
            label=label,
            probability=prob,
            threshold=float(thresh),
            detected=prob >= float(thresh),
        )
        for label, prob, thresh in zip(class_names, probs, thresholds, strict=True)
    ]

    no_finding_score = all_predictions[0].probability
    detected_pathologies = sorted(
        [p for p in all_predictions[1:] if p.detected],
        key=lambda p: p.probability,
        reverse=True,
    )

    return DenseNetAnalyzeResponse(
        detected_pathologies=detected_pathologies,
        all_predictions=all_predictions,
        no_finding_score=no_finding_score,
    )
