"""Test helpers shared by the test files."""
import hashlib
import re

import numpy as np

DIMENSIONS = 256


def fake_embed(texts, is_query):
    """Bag-of-words vectors: texts sharing words are 'similar'. Stands in for the real model."""
    vectors = np.zeros((len(texts), DIMENSIONS), dtype=np.float32)
    for row, text in enumerate(texts):
        for word in re.findall(r"[a-z]+", text.lower()):
            vectors[row, int(hashlib.md5(word.encode()).hexdigest(), 16) % DIMENSIONS] += 1
        norm = np.linalg.norm(vectors[row])
        if norm:
            vectors[row] /= norm
    return vectors
