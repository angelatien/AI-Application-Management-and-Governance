"""Pluggable embedding provider.

Swap providers via EMBEDDING_PROVIDER without touching orchestrator.py or
dedup.py. All providers must return a vector of length settings.embedding_dim
— schema.sql's `vector(1536)` column has to match, so if you change models,
update both.
"""
import hashlib
import re

from openai import AzureOpenAI, OpenAI

from .config import settings


def _openai_client() -> OpenAI:
    return OpenAI(api_key=settings.openai_api_key)


def _azure_openai_client() -> AzureOpenAI:
    return AzureOpenAI(
        azure_endpoint=settings.azure_openai_endpoint,
        api_key=settings.azure_openai_api_key,
        api_version=settings.azure_openai_api_version,
    )


def _fake_embed(text: str, dim: int) -> list[float]:
    """Deterministic, dependency-free stand-in for local/offline testing —
    NOT semantically meaningful in the way a real embedding model is, but
    similar strings hash to similar vectors (character-trigram feature
    hashing), enough to exercise the semantic-dedup code path without an
    API key. Never use in production."""
    normalized = re.sub(r"\s+", " ", text.strip().lower())
    trigrams = [normalized[i : i + 3] for i in range(len(normalized) - 2)] or [normalized]
    vector = [0.0] * dim
    for tri in trigrams:
        digest = int(hashlib.md5(tri.encode("utf-8")).hexdigest(), 16)
        vector[digest % dim] += 1.0 if (digest // dim) % 2 == 0 else -1.0
    norm = sum(v * v for v in vector) ** 0.5
    return [v / norm for v in vector] if norm else vector


def embed_text(text: str) -> list[float]:
    """Returns a single embedding vector for `text`."""
    if settings.embedding_provider == "fake":
        return _fake_embed(text, settings.embedding_dim)
    if settings.embedding_provider == "azure_openai":
        client = _azure_openai_client()
    elif settings.embedding_provider == "openai":
        client = _openai_client()
    else:
        raise ValueError(f"Unknown EMBEDDING_PROVIDER: {settings.embedding_provider!r}")

    response = client.embeddings.create(model=settings.embedding_model, input=text)
    vector = response.data[0].embedding
    if len(vector) != settings.embedding_dim:
        raise ValueError(
            f"Embedding model {settings.embedding_model!r} returned dim {len(vector)}, "
            f"expected {settings.embedding_dim} (check EMBEDDING_DIM / schema.sql)"
        )
    return vector
