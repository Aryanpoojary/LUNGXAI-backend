import io

import numpy as np
from PIL import Image
import tensorflow as tf


def preprocess_image(image_bytes: bytes, img_size: int = 224) -> tuple[np.ndarray, np.ndarray]:
    """Decode image bytes to RGB, return (preprocessed_batch, original_rgb_array)."""
    img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    original_rgb = np.array(img, dtype=np.uint8)
    resized = img.resize((img_size, img_size), Image.Resampling.BILINEAR)
    arr = np.array(resized, dtype=np.float32)
    batch = np.expand_dims(arr, axis=0)
    preprocessed = tf.keras.applications.densenet.preprocess_input(batch)
    return preprocessed, original_rgb
