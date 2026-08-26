"""
Lightweight retrieval over the Markdown knowledge base.

Why not a vector DB? At ~9 docs / <100 sections total, embedding-based
retrieval is overkill and adds a dependency + API cost for no real gain.
We chunk each doc by its `##` sections and score chunks with a simple
weighted keyword-overlap score (product name match counts extra). This
is fast, has zero external calls, and is easy to explain/defend in the
design note.
"""

import re
from pathlib import Path
from dataclasses import dataclass

KB_ROOT = Path(__file__).parent / "knowledge-base"

STOPWORDS = {
    "the", "a", "an", "and", "or", "but", "is", "are", "was", "were", "to",
    "of", "in", "on", "for", "with", "as", "by", "at", "from", "this",
    "that", "it", "be", "we", "our", "your", "you", "not", "no", "has",
    "have", "had", "will", "can", "please", "currently", "issue",
}


@dataclass
class KBChunk:
    doc_path: str        # relative path, e.g. "products/databridge-pro.md"
    heading: str          # e.g. "Data Ingestion"
    text: str             # full section text
    breadcrumb: str        # e.g. "products/databridge-pro.md > Data Ingestion"


def _tokenize(text: str) -> set[str]:
    words = re.findall(r"[a-zA-Z][a-zA-Z0-9_]+", text.lower())
    return {w for w in words if w not in STOPWORDS and len(w) > 2}


def load_kb_chunks() -> list[KBChunk]:
    """Parse every KB markdown file into ## -level section chunks."""
    chunks: list[KBChunk] = []
    for md_file in sorted(KB_ROOT.rglob("*.md")):
        rel_path = str(md_file.relative_to(KB_ROOT))
        text = md_file.read_text(encoding="utf-8")

        # Split on '##' or '###' headings so specific subsections (e.g.
        # "### Conflict Resolution") become their own chunk instead of
        # being buried inside a large parent section like "## Core Modules".
        parts = re.split(r"\n(?=#{2,3} )", text)
        for part in parts:
            part = part.strip()
            if not part:
                continue
            heading_match = re.match(r"^#{1,3}\s+(.+)", part)
            heading = heading_match.group(1).strip() if heading_match else rel_path
            chunks.append(
                KBChunk(
                    doc_path=rel_path,
                    heading=heading,
                    text=part,
                    breadcrumb=f"{rel_path} > {heading}",
                )
            )
    return chunks


_KB_CHUNKS_CACHE: list[KBChunk] | None = None
_IDF_CACHE: dict[str, float] | None = None


def get_kb_chunks() -> list[KBChunk]:
    global _KB_CHUNKS_CACHE
    if _KB_CHUNKS_CACHE is None:
        _KB_CHUNKS_CACHE = load_kb_chunks()
    return _KB_CHUNKS_CACHE


def _get_idf() -> dict[str, float]:
    """
    Inverse-document-frequency weight per token across all KB chunks.
    Ubiquitous words (e.g. a product's own name, repeated in almost every
    section of its doc) get a low weight; rare, specific words (error
    codes, distinctive nouns like "snowflake") get a high weight. Without
    this, literal product-name mentions dominate scoring regardless of
    actual topical relevance — see kb_retrieval design note.
    """
    global _IDF_CACHE
    if _IDF_CACHE is not None:
        return _IDF_CACHE

    import math

    chunks = get_kb_chunks()
    n_chunks = len(chunks)
    doc_freq: dict[str, int] = {}
    for chunk in chunks:
        for token in _tokenize(chunk.text):
            doc_freq[token] = doc_freq.get(token, 0) + 1

    _IDF_CACHE = {
        token: math.log(n_chunks / df) + 0.1  # +0.1 floor so no token hits 0
        for token, df in doc_freq.items()
    }
    return _IDF_CACHE


def retrieve(query_text: str, product_hint: str | None = None, top_k: int = 3) -> list[tuple[KBChunk, float]]:
    """
    Score every KB chunk against the query text and return the top_k
    (chunk, score) pairs, highest score first. Score = weighted token
    overlap, with a boost if the chunk's doc filename matches a product
    mentioned in the ticket (e.g. "databridge-pro" in the path when the
    ticket says "DataBridge Pro").
    """
    # NOTE: deliberately do NOT fold product_hint tokens into query_tokens.
    # Nearly every chunk in a product's own doc mentions the product name,
    # so scoring on that word would reward trivial mentions over real
    # topical relevance (e.g. matching error codes, symptoms). The product
    # name is used only as a path-based tiebreak boost below.
    query_tokens = _tokenize(query_text)

    product_slug = None
    if product_hint:
        product_slug = re.sub(r"[^a-z0-9]+", "-", product_hint.lower()).strip("-")

    idf = _get_idf()

    scored: list[tuple[KBChunk, float]] = []
    for chunk in get_kb_chunks():
        chunk_tokens = _tokenize(chunk.text)
        overlap = query_tokens & chunk_tokens
        # IDF-weighted overlap: rare/specific shared words count far more
        # than common ones (e.g. the product name repeated everywhere).
        score = sum(idf.get(tok, 0.1) for tok in overlap)

        # Mild boost if this chunk's file is the product's own doc — a
        # tiebreaker, not a dominant signal. Content overlap (including
        # cross-cutting troubleshooting docs, which often hold the real
        # answer for integration/error-code issues) should win on merit.
        if product_slug and product_slug in chunk.doc_path.lower():
            score += 0.5

        # Small boost for heading token overlap (headings are high-signal).
        heading_tokens = _tokenize(chunk.heading)
        score += 0.5 * sum(idf.get(tok, 0.1) for tok in (query_tokens & heading_tokens))

        if score > 0:
            scored.append((chunk, score))

    scored.sort(key=lambda pair: pair[1], reverse=True)
    return scored[:top_k]


if __name__ == "__main__":
    # Quick manual sanity check
    chunks = get_kb_chunks()
    print(f"Loaded {len(chunks)} KB chunks from {len(set(c.doc_path for c in chunks))} docs")
    results = retrieve(
        "Webhook from CloudSync not reaching Snowflake, delivery failures",
        product_hint="CloudSync",
    )
    for chunk, score in results:
        print(f"  [{score:.1f}] {chunk.breadcrumb}")
