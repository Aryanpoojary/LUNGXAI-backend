import unittest
from uuid import uuid4

from pydantic import ValidationError
from sqlalchemy.dialects import postgresql

from app.models.prediction import Prediction
from app.schemas.analysis import ModelPredictionResult
from app.schemas.examples import (
    ANALYSIS_RESPONSE_EXAMPLE,
    EXAMPLE_CLASS_INDEX,
    EXAMPLE_DISEASE,
    EXAMPLE_PROBABILITIES,
)
from app.schemas.prediction import PredictionCreate
from app.utils.disease_labels import DISEASE_INDEX, DISEASE_LABELS


class DiseaseLabelContractTests(unittest.TestCase):
    def test_prediction_output_requires_exact_15_value_mapping(self) -> None:
        probabilities = [0.0] * len(DISEASE_LABELS)
        probabilities[EXAMPLE_CLASS_INDEX] = 0.9
        result = ModelPredictionResult(
            predicted_disease=EXAMPLE_DISEASE,
            class_index=EXAMPLE_CLASS_INDEX,
            confidence=0.9,
            probabilities=probabilities,
            uncertainty=0.1,
            gradcam_path="gradcam.png",
            model_version="DenseNet121",
        )

        self.assertEqual(list(result.probability_map), DISEASE_LABELS)
        self.assertEqual(result.probability_map[EXAMPLE_DISEASE], 0.9)

        invalid_results = [
            {"probabilities": probabilities[:-1]},
            {"class_index": 15},
            {"predicted_disease": DISEASE_LABELS[0]},
            {"probabilities": [1.1] + probabilities[1:]},
            {"confidence": -0.1},
            {"uncertainty": 1.1},
        ]
        base = {
            "predicted_disease": EXAMPLE_DISEASE,
            "class_index": EXAMPLE_CLASS_INDEX,
            "confidence": 0.9,
            "probabilities": probabilities,
            "uncertainty": 0.1,
            "gradcam_path": "gradcam.png",
            "model_version": "DenseNet121",
        }
        for update in invalid_results:
            with self.subTest(update=update), self.assertRaises(ValidationError):
                ModelPredictionResult.model_validate({**base, **update})

    def test_prediction_schema_rejects_unknown_labels_and_wrong_class_index(self) -> None:
        valid = {
            "patient_id": uuid4(),
            "predicted_disease": EXAMPLE_DISEASE,
            "confidence": 0.9,
            "uncertainty": 0.1,
            "probabilities": EXAMPLE_PROBABILITIES,
            "image_path": "temporary://example",
        }
        self.assertEqual(
            PredictionCreate.model_validate(valid).class_index,
            EXAMPLE_CLASS_INDEX,
        )
        with self.assertRaises(ValidationError):
            PredictionCreate.model_validate(
                {**valid, "predicted_disease": "Unsupported"}
            )
        with self.assertRaises(ValidationError):
            PredictionCreate.model_validate(
                {**valid, "class_index": DISEASE_INDEX[EXAMPLE_DISEASE] - 1}
            )

    def test_database_constraint_pairs_only_canonical_label_and_index(self) -> None:
        constraint = next(
            constraint
            for constraint in Prediction.__table__.constraints
            if constraint.name == "ck_predictions_valid_disease_class_index"
        )
        sql = str(constraint.sqltext.compile(dialect=postgresql.dialect()))
        for label in DISEASE_LABELS:
            self.assertIn(label, sql)
        self.assertIn("class_index", sql)

    def test_swagger_analysis_example_has_all_canonical_labels(self) -> None:
        example = ANALYSIS_RESPONSE_EXAMPLE
        self.assertEqual(example["predicted_disease"], EXAMPLE_DISEASE)
        self.assertEqual(example["class_index"], EXAMPLE_CLASS_INDEX)
        self.assertEqual(list(example["probabilities"]), DISEASE_LABELS)


if __name__ == "__main__":
    unittest.main()
