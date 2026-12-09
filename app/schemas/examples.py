from app.utils.disease_labels import DISEASE_LABELS

EXAMPLE_CLASS_INDEX = 7
EXAMPLE_DISEASE = DISEASE_LABELS[EXAMPLE_CLASS_INDEX]
EXAMPLE_PROBABILITIES = {
    label: (0.94 if index == EXAMPLE_CLASS_INDEX else 0.06 / 14)
    for index, label in enumerate(DISEASE_LABELS)
}

PREDICTION_REQUEST_EXAMPLE = {
    "patient_id": "550e8400-e29b-41d4-a716-446655440000",
    "predicted_disease": EXAMPLE_DISEASE,
    "class_index": EXAMPLE_CLASS_INDEX,
    "confidence": 0.94,
    "uncertainty": 0.06,
    "probabilities": EXAMPLE_PROBABILITIES,
    "gradcam_path": "https://example.com/gradcam.png",
    "image_path": "temporary://example-analysis",
}

PREDICTION_RESPONSE_EXAMPLE = {
    "prediction_id": "550e8400-e29b-41d4-a716-446655440001",
    **PREDICTION_REQUEST_EXAMPLE,
    "source": "AI",
    "prediction_source": "AI",
    "ai_model_version": "DenseNet121",
    "model_version": "DenseNet121",
    "inference_time_ms": 125.4,
    "inference_time": 125.4,
    "gradcam_available": True,
    "created_at": "2026-12-01T10:00:00Z",
}

ANALYSIS_RESPONSE_EXAMPLE = {
    "prediction_id": PREDICTION_RESPONSE_EXAMPLE["prediction_id"],
    "patient_id": PREDICTION_RESPONSE_EXAMPLE["patient_id"],
    "predicted_disease": EXAMPLE_DISEASE,
    "class_index": EXAMPLE_CLASS_INDEX,
    "confidence": 0.94,
    "uncertainty": 0.06,
    "probabilities": EXAMPLE_PROBABILITIES,
    "gradcam_path": "https://example.com/gradcam.png",
    "gradcam_available": True,
    "source": "AI",
    "prediction_source": "AI",
    "ai_model_version": "DenseNet121",
    "model_version": "DenseNet121",
    "inference_time_ms": 125.4,
    "inference_time": 125.4,
    "created_at": "2026-12-01T10:00:00Z",
}

ANALYTICS_RESPONSE_EXAMPLE = {
    "total_patients": 24,
    "total_predictions": 18,
    "predictions_today": 2,
    "predictions_this_month": 7,
    "disease_distribution": [
        {
            "disease": disease,
            "count": 10 if index == EXAMPLE_CLASS_INDEX else (8 if index == 2 else 0),
        }
        for index, disease in enumerate(DISEASE_LABELS)
    ],
    "most_common_disease": {
        "disease": EXAMPLE_DISEASE,
        "count": 10,
    },
    "top_diseases": [
        {"disease": EXAMPLE_DISEASE, "count": 10},
        {"disease": DISEASE_LABELS[2], "count": 8},
    ],
    "average_confidence": 0.91,
    "average_uncertainty": 0.09,
    "monthly_predictions": [
        {"month": "2026-12", "count": 7},
        {"month": "2026-11", "count": 11},
    ],
    "recent_predictions": [
        {
            "prediction_id": "550e8400-e29b-41d4-a716-446655440001",
            "patient_id": "550e8400-e29b-41d4-a716-446655440000",
            "patient_name": "Alex Morgan",
            "predicted_disease": EXAMPLE_DISEASE,
            "class_index": EXAMPLE_CLASS_INDEX,
            "source": "AI",
            "prediction_source": "AI",
            "ai_model_version": "DenseNet121",
            "model_version": "DenseNet121",
            "inference_time_ms": 125.4,
            "inference_time": 125.4,
            "confidence": 0.94,
            "uncertainty": 0.06,
            "gradcam_available": True,
            "created_at": "2026-12-01T10:00:00Z",
        }
    ],
}

REPORT_SEARCH_RESPONSE_EXAMPLE = {
    "items": [
        {
            "report_id": "550e8400-e29b-41d4-a716-446655440020",
            "prediction_id": "550e8400-e29b-41d4-a716-446655440001",
            "patient_id": "550e8400-e29b-41d4-a716-446655440000",
            "patient_identifier": "P-10042",
            "patient_name": "Alex Morgan",
            "predicted_disease": EXAMPLE_DISEASE,
            "class_index": EXAMPLE_CLASS_INDEX,
            "confidence": 0.94,
            "uncertainty": 0.06,
            "source": "AI",
            "ai_model_version": "DenseNet121",
            "inference_time_ms": 125.4,
            "filename": "prediction-report-example.pdf",
            "content_type": "application/pdf",
            "file_size_bytes": 20480,
            "generated_at": "2026-12-01T10:00:00Z",
        }
    ],
    "total": 1,
    "page": 1,
    "page_size": 20,
    "total_pages": 1,
}
