"""Integration tests for the ContextStore using in-memory ChromaDB.

Tests use a mock embedder to avoid loading heavy ML models,
returning fixed-dimension random vectors (dim=384 to match all-MiniLM-L6-v2).
"""

from __future__ import annotations

import random
from typing import Any
from unittest.mock import MagicMock

import chromadb
import pytest

from kiro_pilot.config.settings import ContextStoreConfig
from kiro_pilot.context_store.store import ContextStore
from kiro_pilot.core.models import DocType, Document


class MockEmbedder:
    """Mock embedder that returns deterministic random vectors of dimension 384."""

    def __init__(self, dim: int = 384) -> None:
        self.dim = dim
        self._cache: dict[str, list[float]] = {}

    def embed_text(self, text: str) -> list[float]:
        """Return a consistent random vector for the same text."""
        if text not in self._cache:
            # Use text hash as seed for reproducibility
            seed = hash(text) % (2**32)
            rng = random.Random(seed)
            self._cache[text] = [rng.random() for _ in range(self.dim)]
        return self._cache[text]

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        """Return consistent random vectors for each text."""
        return [self.embed_text(t) for t in texts]


@pytest.fixture
def mock_embedder() -> MockEmbedder:
    """Provide a mock embedder for testing."""
    return MockEmbedder()


@pytest.fixture
def chroma_client() -> chromadb.ClientAPI:
    """Provide a fresh in-memory ChromaDB client for each test."""
    return chromadb.EphemeralClient()


@pytest.fixture
def context_store(mock_embedder: MockEmbedder, chroma_client: chromadb.ClientAPI) -> ContextStore:
    """Provide a ContextStore with mocked embedder and in-memory ChromaDB."""
    import uuid

    config = ContextStoreConfig(chunk_size=256)
    store = ContextStore(
        config=config,
        embedder=mock_embedder,  # type: ignore[arg-type]
        chroma_client=chroma_client,
        collection_name=f"test_{uuid.uuid4().hex[:8]}",
    )
    return store


SAMPLE_PRD = """# Product Requirements Document

## Overview

Kiro Pilot is a local supervisory agent that monitors and guides the Kiro AI tool
running in VS Code. It provides automated approval decisions, drift detection,
and context-aware assistance.

## Key Features

### Automated Approval Engine
The system shall automatically evaluate approval requests based on configurable rules.
Low-risk actions should be auto-approved while high-risk actions require human confirmation.

### Drift Detection
The system shall continuously monitor the AI agent's actions and compare them against
the approved plan. Any significant deviation should trigger an alert.

### Context Store
A semantic knowledge base that stores and retrieves project documents including PRDs,
architecture docs, and implementation plans.

## Non-Functional Requirements

- Response time: Approval decisions within 500ms
- Reliability: 99.9% uptime during development sessions
- Security: All data stored locally, no external API calls for sensitive content
"""

SAMPLE_ARCHITECTURE = """# System Architecture

## Component Overview

The system consists of five main components:

1. Context Store - ChromaDB-backed semantic search
2. Approval Engine - Rule-based decision system
3. Drift Detector - Plan vs. reality comparison
4. UI Automation - Windows accessibility integration
5. Dashboard - Real-time monitoring interface

## Data Flow

Documents are ingested into the context store where they are chunked, embedded,
and stored for semantic retrieval. The approval engine queries relevant context
when making decisions.
"""


class TestContextStoreIngest:
    """Tests for document ingestion."""

    async def test_ingest_text(self, context_store: ContextStore) -> None:
        """Can ingest raw text."""
        doc_id = await context_store.ingest_document(
            text=SAMPLE_PRD,
            doc_type=DocType.PRD,
            metadata={"title": "Test PRD"},
        )
        assert doc_id is not None
        assert len(doc_id) > 0

    async def test_ingest_and_list(self, context_store: ContextStore) -> None:
        """Ingested documents appear in list_documents."""
        await context_store.ingest_document(
            text=SAMPLE_PRD,
            doc_type=DocType.PRD,
            metadata={"title": "Test PRD"},
        )
        docs = await context_store.list_documents()
        assert len(docs) >= 1
        assert any(d["doc_type"] == "prd" for d in docs)

    async def test_ingest_multiple_types(self, context_store: ContextStore) -> None:
        """Can ingest documents of different types."""
        await context_store.ingest_document(
            text=SAMPLE_PRD,
            doc_type=DocType.PRD,
            metadata={"title": "PRD"},
        )
        await context_store.ingest_document(
            text=SAMPLE_ARCHITECTURE,
            doc_type=DocType.ARCHITECTURE,
            metadata={"title": "Architecture"},
        )
        docs = await context_store.list_documents()
        doc_types = {d["doc_type"] for d in docs}
        assert "prd" in doc_types
        assert "architecture" in doc_types

    async def test_ingest_requires_text_or_path(self, context_store: ContextStore) -> None:
        """Ingestion raises ValueError if neither text nor path provided."""
        with pytest.raises(ValueError, match="Either text or path must be provided"):
            await context_store.ingest_document()

    async def test_re_ingest_replaces_chunks(self, context_store: ContextStore) -> None:
        """Re-ingesting a document with same ID replaces old chunks."""
        metadata = {"id": "fixed-id", "title": "Test"}
        await context_store.ingest_document(
            text="Original content here.",
            doc_type=DocType.SPEC,
            metadata=metadata,
        )
        await context_store.ingest_document(
            text="Updated content here.",
            doc_type=DocType.SPEC,
            metadata=metadata,
        )
        docs = await context_store.list_documents()
        # Should still have only one unique doc_id
        doc_ids = [d["doc_id"] for d in docs]
        assert doc_ids.count("fixed-id") == 1


class TestContextStoreQuery:
    """Tests for semantic search and querying."""

    async def test_query_returns_results(self, context_store: ContextStore) -> None:
        """Querying after ingestion returns results."""
        await context_store.ingest_document(
            text=SAMPLE_PRD,
            doc_type=DocType.PRD,
            metadata={"title": "PRD"},
        )
        results = await context_store.search("approval engine")
        assert len(results) > 0

    async def test_query_results_have_scores(self, context_store: ContextStore) -> None:
        """Query results include relevance scores."""
        await context_store.ingest_document(
            text=SAMPLE_PRD,
            doc_type=DocType.PRD,
            metadata={"title": "PRD"},
        )
        results = await context_store.search("automated approval")
        assert len(results) > 0
        for result in results:
            assert "score" in result
            assert isinstance(result["score"], float)

    async def test_query_results_have_documents(self, context_store: ContextStore) -> None:
        """Query results contain Document objects."""
        await context_store.ingest_document(
            text=SAMPLE_PRD,
            doc_type=DocType.PRD,
            metadata={"title": "PRD"},
        )
        results = await context_store.search("drift detection")
        assert len(results) > 0
        for result in results:
            assert "document" in result
            doc = result["document"]
            assert isinstance(doc, Document)
            assert doc.content  # non-empty

    async def test_filter_by_doc_type(self, context_store: ContextStore) -> None:
        """Can filter search results by document type."""
        await context_store.ingest_document(
            text=SAMPLE_PRD,
            doc_type=DocType.PRD,
            metadata={"title": "PRD"},
        )
        await context_store.ingest_document(
            text=SAMPLE_ARCHITECTURE,
            doc_type=DocType.ARCHITECTURE,
            metadata={"title": "Architecture"},
        )

        # Filter to only architecture docs
        results = await context_store.search(
            "system components",
            doc_type_filter=DocType.ARCHITECTURE,
        )
        for result in results:
            assert result["metadata"]["doc_type"] == "architecture"

    async def test_query_interface_method(self, context_store: ContextStore) -> None:
        """The IContextStore.query interface method works correctly."""
        await context_store.ingest_document(
            text=SAMPLE_PRD,
            doc_type=DocType.PRD,
            metadata={"title": "PRD"},
        )
        docs = await context_store.query("approval requests", top_k=3)
        assert len(docs) > 0
        assert all(isinstance(d, Document) for d in docs)

    async def test_get_relevant_context_interface(self, context_store: ContextStore) -> None:
        """The IContextStore.get_relevant_context interface works."""
        await context_store.ingest_document(
            text=SAMPLE_PRD,
            doc_type=DocType.PRD,
            metadata={"title": "PRD"},
        )
        docs = await context_store.get_relevant_context(
            action_type="file_create",
            context={"file": "src/main.py"},
        )
        assert isinstance(docs, list)

    async def test_get_context_string(self, context_store: ContextStore) -> None:
        """get_context_string returns a formatted context string."""
        await context_store.ingest_document(
            text=SAMPLE_PRD,
            doc_type=DocType.PRD,
            metadata={"title": "PRD"},
        )
        context_str = await context_store.get_context_string("approval handling")
        assert isinstance(context_str, str)
        assert len(context_str) > 0
        assert "relevance:" in context_str

    async def test_empty_store_query(self, context_store: ContextStore) -> None:
        """Querying an empty store returns no results."""
        results = await context_store.search("anything")
        assert results == []


class TestContextStoreDelete:
    """Tests for document deletion."""

    async def test_delete_document(self, context_store: ContextStore) -> None:
        """Deleting a document removes it from the store."""
        doc_id = await context_store.ingest_document(
            text="Test content for deletion.",
            doc_type=DocType.SPEC,
            metadata={"title": "To Delete"},
        )
        await context_store.delete_document(doc_id)
        docs = await context_store.list_documents()
        assert not any(d["doc_id"] == doc_id for d in docs)

    async def test_delete_nonexistent_does_not_error(self, context_store: ContextStore) -> None:
        """Deleting a nonexistent document does not raise."""
        await context_store.delete_document("nonexistent-id")


class TestContextStoreIngestDocument:
    """Tests for the IContextStore.ingest interface method."""

    async def test_ingest_document_model(self, context_store: ContextStore) -> None:
        """Can ingest a Document model object via the interface method."""
        doc = Document(
            id="model-doc-001",
            title="Model Document",
            content="This is content from a Document model.",
            doc_type=DocType.PRD,
            metadata={"author": "test"},
        )
        await context_store.ingest(doc)
        docs = await context_store.list_documents()
        assert any(d["doc_id"] == "model-doc-001" for d in docs)
