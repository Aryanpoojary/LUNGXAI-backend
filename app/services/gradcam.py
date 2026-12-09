import base64
from pathlib import Path
from uuid import uuid4

import cv2
import numpy as np
import tensorflow as tf

from app.config import get_model_config
from app.schemas.analysis import GradcamResponse
from app.services.model_loader import DenseNetModelBundle


def generate_gradcam(
    bundle: DenseNetModelBundle,
    preprocessed_batch: np.ndarray,
    original_rgb: np.ndarray,
    target_index: int | None = None,
) -> GradcamResponse:
    cfg = get_model_config()
    class_names: list[str] = cfg["class_names"]

    inputs = tf.cast(preprocessed_batch, tf.float32)
    with tf.GradientTape() as tape:
        conv_outputs, predictions = bundle.gradcam_model(inputs, training=False)
        if target_index is None:
            # Pick highest-scoring pathology (indices 1..14) if any, else index 0
            pathology_scores = predictions[0, 1:]
            target_index = int(tf.argmax(pathology_scores).numpy()) + 1
        loss = predictions[:, target_index]

    grads = tape.gradient(loss, conv_outputs)
    pooled_grads = tf.reduce_mean(grads, axis=(0, 1, 2))
    conv_map = conv_outputs[0]
    heatmap = tf.reduce_sum(conv_map * pooled_grads, axis=-1)
    heatmap = tf.maximum(heatmap, 0)
    max_val = tf.reduce_max(heatmap)
    if max_val > 0:
        heatmap = heatmap / max_val
    heatmap_np = heatmap.numpy()

    orig_h, orig_w = original_rgb.shape[:2]
    heatmap_resized = cv2.resize(heatmap_np, (orig_w, orig_h))
    heatmap_uint8 = np.uint8(255 * heatmap_resized)
    heatmap_bgr = cv2.applyColorMap(heatmap_uint8, cv2.COLORMAP_JET)
    heatmap_rgb = cv2.cvtColor(heatmap_bgr, cv2.COLOR_BGR2RGB)

    blended = cv2.addWeighted(original_rgb, 0.6, heatmap_rgb, 0.4, 0)

    outputs_dir = Path(__file__).resolve().parent.parent.parent / "outputs"
    outputs_dir.mkdir(parents=True, exist_ok=True)
    filename = f"{uuid4()}.png"
    out_path = outputs_dir / filename
    cv2.imwrite(str(out_path), cv2.cvtColor(blended, cv2.COLOR_RGB2BGR))

    ok, buf = cv2.imencode(".png", cv2.cvtColor(blended, cv2.COLOR_RGB2BGR))
    if not ok:
        raise RuntimeError("Failed to encode Grad-CAM PNG")
    b64 = base64.b64encode(buf.tobytes()).decode("ascii")

    return GradcamResponse(
        gradcam_path=f"outputs/{filename}",
        gradcam_base64=b64,
        target_class=class_names[target_index],
        target_index=target_index,
        probability=float(predictions[0, target_index].numpy()),
    )
