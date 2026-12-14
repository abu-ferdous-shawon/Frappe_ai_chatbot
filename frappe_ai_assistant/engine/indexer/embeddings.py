"""Embedding backends for metadata cards and search queries."""
import hashlib
import re
import time
from collections.abc import Iterator

import httpx2
import numpy as np

from frappe_ai_assistant.engine.core.sites import SiteConfig


MAX_ATTEMPTS = 10      # on 429/503 wait 30s, 60s, 90s ... up to 120s between tries
PACE_SECONDS = 1.5     # small pause between batches to stay under the per-minute quota


class EmbeddingError(RuntimeError):
    pass


class LocalEmbeddings:
    """Deterministic word and character features for offline lexical search."""

    dimension = 512

    def encode(self, texts: list[str], *, query: bool = False) -> Iterator[np.ndarray]:
        for text in texts:
            vector = np.zeros(self.dimension, dtype=np.float32)
            for token in re.findall(r"[^\W_]+", text.casefold()):
                padded = f"^{token}$"
                grams = (padded[i:i + 3] for i in range(len(padded) - 2))
                for feature in (token, token, *grams):
                    slot = int.from_bytes(hashlib.blake2s(feature.encode(), digest_size=4).digest())
                    vector[slot % self.dimension] += 1 if slot & 512 else -1
            yield vector


class GeminiEmbeddings:
    dimension = 768

    def __init__(self, api_key: str, model: str):
        from google import genai
        from google.genai import types

        if not api_key:
            raise EmbeddingError("Configure GEMINI_API_KEY or the site's gemini_api_key_env")
        self.client = genai.Client(
            api_key=api_key,
            vertexai=False,
            http_options=types.HttpOptions(
                timeout=90_000,
                retry_options=types.HttpRetryOptions(
                    attempts=3, max_delay=15, http_status_codes=[429, 500, 502, 503, 504],
                ),
            ),
        )
        self.model = model

    def encode(self, texts: list[str], *, query: bool = False) -> Iterator[np.ndarray]:
        from google.genai import errors, types

        model = self.model.removeprefix("models/")
        config = {"output_dimensionality": self.dimension}
        if model == "gemini-embedding-001":
            config["task_type"] = "RETRIEVAL_QUERY" if query else "RETRIEVAL_DOCUMENT"
        batch_size = 32
        for start in range(0, len(texts), batch_size):
            batch = texts[start:start + batch_size]
            for attempt in range(1, MAX_ATTEMPTS + 1):
                try:
                    response = self.client.models.embed_content(
                        model=self.model,
                        contents=[types.Content(parts=[types.Part.from_text(text=text)]) for text in batch],
                        config=types.EmbedContentConfig(**config),
                    )
                    break
                except errors.APIError as exc:
                    if exc.code in (429, 503) and attempt < MAX_ATTEMPTS:
                        time.sleep(min(30 * attempt, 120))
                        continue
                    raise EmbeddingError(f"Gemini embedding request failed (HTTP {exc.code})") from None
                except httpx2.TransportError:
                    if attempt < MAX_ATTEMPTS:
                        time.sleep(min(10 * attempt, 60))
                        continue
                    raise EmbeddingError("Could not reach the Gemini embedding API") from None
            if not query:
                time.sleep(PACE_SECONDS)
            rows = response.embeddings or []
            if len(rows) != len(batch):
                raise EmbeddingError(f"{self.model} returned {len(rows)} embeddings for {len(batch)} inputs")
            yield from (np.asarray(row.values, dtype=np.float32) for row in rows)

    def close(self) -> None:
        self.client.close()


def create_embedder(site: SiteConfig) -> LocalEmbeddings | GeminiEmbeddings:
    provider = site.embedding_provider.casefold()
    if provider == "local":
        return LocalEmbeddings()
    if provider == "gemini":
        return GeminiEmbeddings(site.gemini_api_key.get_secret_value(), site.embedding_model)
    raise EmbeddingError(f"Unknown embedding provider {provider!r}. Supported: gemini, local")
