"""Context store implementation using ChromaDB for persistence and semantic search.

Implements the IContextStore interface. Provides document ingestion with chunking
and embedding, semantic search with relevance scoring, and bulk operations.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any

import chromadb

from kiro_pilot.config.settings import ContextStoreConfig
from kiro_pilot.context_store.chunker import DocumentChunker
from kiro_pilot.context_store.embedder import Embedder
from kiro_pilot.core.interfaces import IContextStore
from kiro_pilot.core.models import DocType, Document

# File extensions to format mapping
EXTENSION_FORMAT_MAP: dict[str, str] = {
    ".md": "markdown",
    ".txt": "plain",
    ".rst": "plain",
    ".yaml": "structured",
    ".yml": "structured",
    ".json": "structured",
}

SUPPORTED_EXTENSIONS: set[str] = set(EXTENSION_FORMAT_MAP.keys())


class ContextStore(IContextStore):
    """ChromaDB-backed context store with document ingestion and semantic search.

    Uses ChromaDB with persistent local storage for vector search,
    a sentence-transformers model for embeddings, and intelligent
    document chunking to handle various document formats.
    """

    def __init__(
        self,
        config: ContextStoreConfig | None = None,
        persist_directory: str | None = None,
        embedder: Embedder | None = None,
        chroma_client: chromadb.ClientAPI | None = None,
        collection_name: str = "kiro_pilot_documents",
    ) -> None:
        """Initialize the context store.

        Args:
            config: Context store configuration. Uses defaults if not provided.
            persist_directory: Path for ChromaDB persistence.
                Defaults to ~/.kiro-pilot/chromadb/.
            embedder: Optional embedder instance (useful for testing with mocks).
            chroma_client: Optional ChromaDB client (useful for testing with in-memory).
            collection_name: Name for the ChromaDB collection.
        """
        self.config = config or ContextStoreConfig()
        self._persist_directory = persist_directory or os.path.expanduser(
            "~/.kiro-pilot/chromadb/"
        )
        self._chunker = DocumentChunker(chunk_size=self.config.chunk_size)
        self._embedder = embedder or Embedder(model_name=self.config.embedding_model)

        if chroma_client is not None:
            self._client = chroma_client
        else:
            self._client = chromadb.PersistentClient(path=self._persist_directory)

        self._collection = self._client.get_or_create_collection(
            name=collection_name,
            metadata={"hnsw:space": "cosine"},
        )

    # ---- IContextStore interface implementation ----

    async def ingest(self, document: Document) -> None:
        """Ingest a document into the context store.

        Chunks the document content, embeds each chunk, and stores in ChromaDB.
        """
        await self.ingest_document(
            text=document.content,
            doc_type=document.doc_type,
            metadata={
                "id": document.id,
                "title": document.title,
                **document.metadata,
            },
        )

    async def query(self, query: str, top_k: int = 5) -> list[Document]:
        """Query the context store for relevant documents.

        Args:
            query: The search query text.
            top_k: Number of results to return.

        Returns:
            A list of Document objects ordered by relevance.
        """
        results = await self.search(query, n_results=top_k)
        return [r["document"] for r in results]

    async def get_relevant_context(
        self, action_type: str, context: dict[str, Any]
    ) -> list[Document]:
        """Get context relevant to a specific action and its context.

        Constructs a query from the action type and context, then performs
        semantic search.
        """
        # Build a query string from action type and context
        query_parts = [f"Action: {action_type}"]
        for key, value in context.items():
            query_parts.append(f"{key}: {value}")
        query_str = ". ".join(query_parts)

        return await self.query(query_str, top_k=5)

    # ---- Extended methods beyond the interface ----

    async def ingest_document(
        self,
        text: str | None = None,
        path: str | Path | None = None,
        doc_type: DocType | str = DocType.SPEC,
        metadata: dict[str, Any] | None = None,
    ) -> str:
        """Ingest a document from text or file path.

        Args:
            text: The document text content. Mutually exclusive with path.
            path: Path to a file to ingest. Mutually exclusive with text.
            doc_type: The document type classification.
            metadata: Additional metadata to store with the document.

        Returns:
            The document ID assigned to this ingestion.

        Raises:
            ValueError: If neither text nor path is provided.
        """
        if text is None and path is None:
            raise ValueError("Either text or path must be provided")

        metadata = metadata or {}
        doc_type_str = doc_type.value if isinstance(doc_type, DocType) else doc_type

        # Read from file if path provided
        if path is not None:
            file_path = Path(path)
            text = file_path.read_text(encoding="utf-8")
            metadata.setdefault("source_path", str(file_path))
            metadata.setdefault("filename", file_path.name)
            format_hint = EXTENSION_FORMAT_MAP.get(file_path.suffix.lower(), "plain")
        else:
            format_hint = "markdown"  # Default to markdown for raw text

        # Generate a doc_id from content hash or metadata
        doc_id = metadata.get("id") or self._generate_doc_id(text, metadata)  # type: ignore[arg-type]

        # Remove existing chunks for this document (for re-ingestion)
        await self.delete_document(doc_id)

        # Chunk the document
        source = metadata.get("source_path", metadata.get("title", ""))
        chunks = self._chunker.chunk_text(text, format=format_hint, source=source)  # type: ignore[arg-type]

        if not chunks:
            return doc_id

        # Embed all chunks
        chunk_texts = [c.text for c in chunks]
        embeddings = self._embedder.embed_batch(chunk_texts)

        # Store in ChromaDB
        ids = [f"{doc_id}__chunk_{i}" for i in range(len(chunks))]
        metadatas = []
        for i, chunk in enumerate(chunks):
            chunk_meta: dict[str, Any] = {
                "doc_id": doc_id,
                "doc_type": doc_type_str,
                "chunk_index": i,
                **{k: v for k, v in metadata.items() if isinstance(v, (str, int, float, bool))},
                **{k: v for k, v in chunk.metadata.items() if isinstance(v, (str, int, float, bool))},
            }
            metadatas.append(chunk_meta)

        self._collection.add(
            ids=ids,
            documents=chunk_texts,
            embeddings=embeddings,
            metadatas=metadatas,
        )

        return doc_id

    async def search(
        self,
        question: str,
        n_results: int = 5,
        doc_type_filter: DocType | str | None = None,
    ) -> list[dict[str, Any]]:
        """Semantic search returning ranked results with relevance scores.

        Args:
            question: The search query.
            n_results: Maximum number of results to return.
            doc_type_filter: Optional filter by document type.

        Returns:
            A list of dicts with 'document', 'score', 'chunk_text', and 'metadata'.
        """
        query_embedding = self._embedder.embed_text(question)

        where_filter: dict[str, Any] | None = None
        if doc_type_filter is not None:
            doc_type_str = (
                doc_type_filter.value
                if isinstance(doc_type_filter, DocType)
                else doc_type_filter
            )
            where_filter = {"doc_type": doc_type_str}

        query_params: dict[str, Any] = {
            "query_embeddings": [query_embedding],
            "n_results": n_results,
        }
        if where_filter:
            query_params["where"] = where_filter

        results = self._collection.query(**query_params)

        # Build result list
        output: list[dict[str, Any]] = []
        if results and results["documents"] and results["documents"][0]:
            documents = results["documents"][0]
            metadatas = results["metadatas"][0] if results["metadatas"] else [{}] * len(documents)
            distances = results["distances"][0] if results["distances"] else [0.0] * len(documents)

            for doc_text, meta, distance in zip(documents, metadatas, distances):
                # ChromaDB returns distances; for cosine, score = 1 - distance
                score = 1.0 - distance

                # Reconstruct a Document model for the result
                doc = Document(
                    id=meta.get("doc_id", "unknown") if meta else "unknown",
                    title=meta.get("title", meta.get("filename", "")) if meta else "",
                    content=doc_text,
                    doc_type=DocType(meta["doc_type"]) if meta and "doc_type" in meta else DocType.SPEC,
                    metadata=dict(meta) if meta else {},
                )

                output.append({
                    "document": doc,
                    "score": score,
                    "chunk_text": doc_text,
                    "metadata": dict(meta) if meta else {},
                })

        return output

    async def get_context_string(self, action_description: str, n_results: int = 5) -> str:
        """Convenience method that queries and formats results as a context string.

        Args:
            action_description: Description of the action needing context.
            n_results: Number of results to include.

        Returns:
            A formatted string containing the relevant context.
        """
        results = await self.search(action_description, n_results=n_results)

        if not results:
            return "No relevant context found."

        parts: list[str] = []
        for i, result in enumerate(results, 1):
            score = result["score"]
            chunk = result["chunk_text"]
            meta = result["metadata"]
            section = meta.get("section", "")
            source = meta.get("source", meta.get("source_path", ""))

            header = f"[{i}] (relevance: {score:.2f})"
            if source:
                header += f" from: {source}"
            if section:
                header += f" | section: {section}"

            parts.append(f"{header}\n{chunk}")

        return "\n\n---\n\n".join(parts)

    async def ingest_directory(
        self,
        path: str | Path,
        recursive: bool = True,
        doc_type: DocType | str = DocType.SPEC,
    ) -> list[str]:
        """Bulk ingest all supported files from a directory.

        Args:
            path: Path to the directory.
            recursive: Whether to recurse into subdirectories.
            doc_type: Default document type for ingested files.

        Returns:
            A list of document IDs for all ingested files.
        """
        dir_path = Path(path)
        if not dir_path.is_dir():
            raise ValueError(f"Path is not a directory: {path}")

        doc_ids: list[str] = []
        pattern = "**/*" if recursive else "*"

        for file_path in dir_path.glob(pattern):
            if file_path.is_file() and file_path.suffix.lower() in SUPPORTED_EXTENSIONS:
                doc_id = await self.ingest_document(
                    path=file_path,
                    doc_type=doc_type,
                    metadata={"source_path": str(file_path)},
                )
                doc_ids.append(doc_id)

        return doc_ids

    async def delete_document(self, doc_id: str) -> None:
        """Delete all chunks associated with a document ID.

        Args:
            doc_id: The document ID to delete.
        """
        try:
            # Find all chunk IDs for this document
            existing = self._collection.get(
                where={"doc_id": doc_id},
            )
            if existing and existing["ids"]:
                self._collection.delete(ids=existing["ids"])
        except Exception:
            # Document may not exist yet, which is fine
            pass

    async def list_documents(self) -> list[dict[str, Any]]:
        """Return all ingested document metadata.

        Returns:
            A list of dicts with document metadata (one per unique doc_id).
        """
        all_data = self._collection.get()
        if not all_data or not all_data["metadatas"]:
            return []

        # De-duplicate by doc_id
        seen_docs: dict[str, dict[str, Any]] = {}
        for meta in all_data["metadatas"]:
            if meta:
                doc_id = meta.get("doc_id", "unknown")
                if doc_id not in seen_docs:
                    seen_docs[doc_id] = {
                        "doc_id": doc_id,
                        "doc_type": meta.get("doc_type", ""),
                        "title": meta.get("title", ""),
                        "filename": meta.get("filename", ""),
                        "source_path": meta.get("source_path", ""),
                    }

        return list(seen_docs.values())

    def _generate_doc_id(self, text: str, metadata: dict[str, Any]) -> str:
        """Generate a unique document ID from content and metadata."""
        source = metadata.get("source_path", metadata.get("title", ""))
        if source:
            return hashlib.sha256(source.encode()).hexdigest()[:16]
        return hashlib.sha256(text.encode()).hexdigest()[:16]
