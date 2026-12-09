from pathlib import Path
from typing import Any

import tensorflow as tf

from app.utils.logger import get_logger

logger = get_logger(__name__)


class DenseNetModelBundle:
    def __init__(self, model: tf.keras.Model, gradcam_model: tf.keras.Model) -> None:
        self.model = model
        self.gradcam_model = gradcam_model


_bundle: DenseNetModelBundle | None = None


def _build_gradcam_model(model: tf.keras.Model) -> tf.keras.Model:
    densenet_layer = model.get_layer("densenet121")
    conv_output = densenet_layer.get_layer("relu").output

    gap_layer = None
    dense_layer = None
    for layer in model.layers:
        if isinstance(layer, tf.keras.layers.GlobalAveragePooling2D):
            gap_layer = layer
        elif isinstance(layer, tf.keras.layers.Dense):
            dense_layer = layer

    if gap_layer is None or dense_layer is None:
        raise RuntimeError("Could not locate GlobalAveragePooling2D and Dense layers for Grad-CAM")

    x = gap_layer(conv_output)
    preds = dense_layer(x)
    return tf.keras.Model(inputs=densenet_layer.input, outputs=[conv_output, preds])


def load_densenet_bundle() -> DenseNetModelBundle:
    global _bundle
    if _bundle is not None:
        return _bundle

    weights_path = Path(__file__).resolve().parent.parent.parent / "weights" / "densenet121_v1.keras"
    if not weights_path.exists():
        raise FileNotFoundError(f"Model weights not found at {weights_path}")

    logger.info("Loading DenseNet-121 model from %s", weights_path)
    model = tf.keras.models.load_model(weights_path, compile=False)
    gradcam_model = _build_gradcam_model(model)
    _bundle = DenseNetModelBundle(model=model, gradcam_model=gradcam_model)
    logger.info("DenseNet-121 model and Grad-CAM sub-model loaded")
    return _bundle


def get_densenet_bundle() -> DenseNetModelBundle | None:
    return _bundle
