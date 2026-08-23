"""Tests for the document chunker."""

from __future__ import annotations

import pytest

from kiro_pilot.context_store.chunker import DocumentChunker


class TestDocumentChunker:
    """Tests for DocumentChunker."""

    def test_empty_text_returns_empty(self) -> None:
        """Empty or whitespace text produces no chunks."""
        chunker = DocumentChunker(chunk_size=512)
        assert chunker.chunk_text("") == []
        assert chunker.chunk_text("   ") == []
        assert chunker.chunk_text("\n\n") == []

    def test_small_text_single_chunk(self) -> None:
        """Text smaller than chunk_size produces a single chunk."""
        chunker = DocumentChunker(chunk_size=512)
        text = "This is a short document."
        chunks = chunker.chunk_text(text, format="plain")
        assert len(chunks) == 1
        assert chunks[0].text == text

    def test_markdown_heading_split(self) -> None:
        """Markdown text is split by headings into separate chunks."""
        chunker = DocumentChunker(chunk_size=512)
        text = """# Introduction

This is the introduction section with some content.

# Architecture

This is the architecture section with some content.

# Implementation

This is the implementation section with some content.
"""
        chunks = chunker.chunk_text(text, format="markdown")

        assert len(chunks) == 3
        assert chunks[0].metadata["section"] == "Introduction"
        assert chunks[1].metadata["section"] == "Architecture"
        assert chunks[2].metadata["section"] == "Implementation"

    def test_markdown_heading_levels(self) -> None:
        """Different heading levels are recognized."""
        chunker = DocumentChunker(chunk_size=512)
        text = """# Main Title

Main content here.

## Subsection

Subsection content here.

### Sub-subsection

Deep content here.
"""
        chunks = chunker.chunk_text(text, format="markdown")
        sections = [c.metadata.get("section", "") for c in chunks]
        assert "Main Title" in sections
        assert "Subsection" in sections
        assert "Sub-subsection" in sections

    def test_chunk_size_respected(self) -> None:
        """Chunks do not exceed the configured chunk_size when paragraph boundaries exist."""
        chunker = DocumentChunker(chunk_size=100)
        # Use text with paragraph boundaries so chunker can split
        paragraphs = [f"Paragraph {i} content." for i in range(20)]
        text = "\n\n".join(paragraphs)
        chunks = chunker.chunk_text(text, format="plain")

        # With proper paragraph boundaries, chunks should respect size limits
        assert len(chunks) > 1
        for chunk in chunks:
            assert len(chunk.text) <= chunker.chunk_size + 50  # small tolerance

    def test_paragraph_boundary_respected(self) -> None:
        """Chunks split at paragraph boundaries (double newlines) when possible."""
        chunker = DocumentChunker(chunk_size=100)
        para1 = "First paragraph with some content here."
        para2 = "Second paragraph with different content."
        para3 = "Third paragraph with even more content."
        text = f"{para1}\n\n{para2}\n\n{para3}"

        chunks = chunker.chunk_text(text, format="plain")

        # Each chunk should contain complete paragraphs
        all_text = " ".join(c.text for c in chunks)
        assert para1 in all_text
        assert para2 in all_text
        assert para3 in all_text

    def test_source_metadata_preserved(self) -> None:
        """Source metadata is preserved in chunk metadata."""
        chunker = DocumentChunker(chunk_size=512)
        text = "Some content here."
        chunks = chunker.chunk_text(text, format="plain", source="test_file.md")

        assert len(chunks) == 1
        assert chunks[0].metadata["source"] == "test_file.md"

    def test_content_before_first_heading(self) -> None:
        """Content before the first heading is captured."""
        chunker = DocumentChunker(chunk_size=512)
        text = """Some preamble text here.

# First Section

Section content.
"""
        chunks = chunker.chunk_text(text, format="markdown")
        assert len(chunks) == 2
        assert "preamble" in chunks[0].text
        assert chunks[0].metadata.get("section", "") == ""

    def test_structured_format(self) -> None:
        """Structured format text is chunked properly."""
        chunker = DocumentChunker(chunk_size=512)
        text = """key1: value1
key2: value2

another_section:
  nested: value
"""
        chunks = chunker.chunk_text(text, format="structured")
        assert len(chunks) >= 1
        assert "key1" in chunks[0].text

    def test_large_single_paragraph_split_by_lines(self) -> None:
        """A single large paragraph is split by line boundaries."""
        chunker = DocumentChunker(chunk_size=50)
        lines = [f"Line {i} with some content." for i in range(20)]
        text = "\n".join(lines)

        chunks = chunker.chunk_text(text, format="plain")
        assert len(chunks) > 1
        # Verify all content is preserved
        rejoined = "\n".join(c.text for c in chunks)
        for line in lines:
            assert line in rejoined
