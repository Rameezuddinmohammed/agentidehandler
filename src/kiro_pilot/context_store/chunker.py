"""Intelligent document chunking for the context store.

Splits documents by headings/sections first, then by paragraph boundaries,
respecting chunk_size from config. Preserves metadata about which section
each chunk came from. Handles markdown, plain text, and structured formats.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass
class Chunk:
    """A chunk of text with associated metadata."""

    text: str
    metadata: dict[str, str] = field(default_factory=dict)


class DocumentChunker:
    """Splits documents into chunks respecting section boundaries and chunk size."""

    def __init__(self, chunk_size: int = 512) -> None:
        self.chunk_size = chunk_size

    def chunk_text(
        self,
        text: str,
        *,
        format: str = "markdown",
        source: str = "",
    ) -> list[Chunk]:
        """Chunk a document into pieces respecting boundaries.

        Args:
            text: The document text to chunk.
            format: The format of the document ('markdown', 'plain', 'structured').
            source: Optional source identifier for metadata.

        Returns:
            A list of Chunk objects with text and metadata.
        """
        if not text.strip():
            return []

        if format == "markdown":
            return self._chunk_markdown(text, source=source)
        elif format == "structured":
            return self._chunk_structured(text, source=source)
        else:
            return self._chunk_plain(text, source=source)

    def _chunk_markdown(self, text: str, source: str = "") -> list[Chunk]:
        """Chunk markdown by headings first, then by paragraph boundaries."""
        sections = self._split_by_headings(text)
        chunks: list[Chunk] = []

        for section_title, section_content in sections:
            section_chunks = self._split_by_size(section_content)
            for chunk_text in section_chunks:
                metadata: dict[str, str] = {}
                if section_title:
                    metadata["section"] = section_title
                if source:
                    metadata["source"] = source
                chunks.append(Chunk(text=chunk_text, metadata=metadata))

        return chunks

    def _chunk_plain(self, text: str, source: str = "") -> list[Chunk]:
        """Chunk plain text by paragraph boundaries."""
        chunks: list[Chunk] = []
        text_chunks = self._split_by_size(text)
        for chunk_text in text_chunks:
            metadata: dict[str, str] = {}
            if source:
                metadata["source"] = source
            chunks.append(Chunk(text=chunk_text, metadata=metadata))
        return chunks

    def _chunk_structured(self, text: str, source: str = "") -> list[Chunk]:
        """Chunk structured text (YAML/JSON) by top-level keys or blocks."""
        # For structured text, we treat double-newline separations as boundaries
        return self._chunk_plain(text, source=source)

    def _split_by_headings(self, text: str) -> list[tuple[str, str]]:
        """Split markdown text into sections based on headings.

        Returns a list of (heading, content) tuples. The first tuple may have
        an empty heading if there is content before the first heading.
        """
        # Match markdown headings (# to ######)
        heading_pattern = re.compile(r"^(#{1,6})\s+(.+)$", re.MULTILINE)
        matches = list(heading_pattern.finditer(text))

        if not matches:
            return [("", text.strip())]

        sections: list[tuple[str, str]] = []

        # Content before the first heading
        if matches[0].start() > 0:
            pre_content = text[: matches[0].start()].strip()
            if pre_content:
                sections.append(("", pre_content))

        # Split by headings
        for i, match in enumerate(matches):
            heading_text = match.group(2).strip()
            start = match.end()
            end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
            content = text[start:end].strip()
            if content:
                sections.append((heading_text, content))

        return sections

    def _split_by_size(self, text: str) -> list[str]:
        """Split text into chunks of at most chunk_size characters.

        Splits at paragraph boundaries (double newline) first, then at
        single newlines if paragraphs are too large.
        """
        if len(text) <= self.chunk_size:
            return [text.strip()] if text.strip() else []

        paragraphs = re.split(r"\n\s*\n", text)
        chunks: list[str] = []
        current_chunk = ""

        for paragraph in paragraphs:
            paragraph = paragraph.strip()
            if not paragraph:
                continue

            # If a single paragraph exceeds chunk_size, split it further by lines
            if len(paragraph) > self.chunk_size:
                # Flush current chunk first
                if current_chunk.strip():
                    chunks.append(current_chunk.strip())
                    current_chunk = ""

                line_chunks = self._split_paragraph_by_lines(paragraph)
                chunks.extend(line_chunks)
                continue

            # Check if adding this paragraph exceeds chunk_size
            if current_chunk and len(current_chunk) + len(paragraph) + 2 > self.chunk_size:
                chunks.append(current_chunk.strip())
                current_chunk = paragraph
            else:
                if current_chunk:
                    current_chunk += "\n\n" + paragraph
                else:
                    current_chunk = paragraph

        if current_chunk.strip():
            chunks.append(current_chunk.strip())

        return chunks

    def _split_paragraph_by_lines(self, paragraph: str) -> list[str]:
        """Split a large paragraph by line boundaries."""
        lines = paragraph.split("\n")
        chunks: list[str] = []
        current_chunk = ""

        for line in lines:
            if current_chunk and len(current_chunk) + len(line) + 1 > self.chunk_size:
                chunks.append(current_chunk.strip())
                current_chunk = line
            else:
                if current_chunk:
                    current_chunk += "\n" + line
                else:
                    current_chunk = line

        if current_chunk.strip():
            chunks.append(current_chunk.strip())

        return chunks
