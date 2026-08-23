"""Wrapper around sentence-transformers for text embedding.

Uses 'all-MiniLM-L6-v2' model by default (configurable).
Caches model loading to avoid repeated initialization.
"""

from __future__ import annotations

from typing import Any


class Embedder:
    """Text embedding using sentence-transformers with model caching."""

    _model_cache: dict[str, Any] = {}

    def __init__(self, model_name: str = "all-MiniLM-L6-v2") -> None:
        self.model_name = model_name
        self._model: Any = None

    @property
    def model(self) -> Any:
        """Lazy-load and cache the sentence-transformers model."""
        if self._model is None:
            if self.model_name in Embedder._model_cache:
                self._model = Embedder._model_cache[self.model_name]
            else:
                from sentence_transformers import SentenceTransformer

                self._model = SentenceTransformer(self.model_name)
                Embedder._model_cache[self.model_name] = self._model
        return self._model

    def embed_text(self, text: str) -> list[float]:
        """Embed a single text string into a vector.

        Args:
            text: The text to embed.

        Returns:
            A list of floats representing the embedding vector.
        """
        embedding = self.model.encode(text, convert_to_numpy=True)
        return embedding.tolist()

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        """Embed a batch of text strings into vectors.

        Args:
            texts: A list of texts to embed.

        Returns:
            A list of embedding vectors (each a list of floats).
        """
        if not texts:
            return []
        embeddings = self.model.encode(texts, convert_to_numpy=True)
        return [emb.tolist() for emb in embeddings]
