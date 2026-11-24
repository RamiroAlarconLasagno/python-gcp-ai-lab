# scripts/ingest.py
"""Indexa policies/ en la tabla policy_chunks.

Fragmenta cada documento por encabezado "## " (conserva documento y sección),
embebe los fragmentos y los guarda. Al reingestar, solo reemplaza los fragmentos
de un documento si cambió su hash; borra los de documentos que ya no existen.

Uso: uv run python -m scripts.ingest   (en Cloud Run: el job quotes-ingest)
"""

import asyncio
import hashlib
import logging

from app import db, llm, rag
from app.config import get_settings

logger = logging.getLogger("ingest")


async def ingest() -> None:
    """Sincroniza el índice con los archivos de policies/."""
    settings = get_settings()
    client = llm.get_client()
    stored = await db.document_hashes()
    files = sorted(rag.POLICIES_DIR.glob("*.md"))
    current = {path.stem for path in files}

    for path in files:
        text = path.read_text(encoding="utf-8")
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        if stored.get(path.stem) == digest:
            logger.info("sin cambios: %s", path.stem)
            continue
        sections = rag.split_sections(path.stem, text)
        vectors, usage = await llm.embed(
            client,
            model=settings.embedding_model,
            texts=[llm.document_text(s.title, f"{s.section}\n{s.content}") for s in sections],
        )
        chunks = [
            db.PolicyChunk(section=s.section, content=s.content, embedding=vector)
            for s, vector in zip(sections, vectors, strict=True)
        ]
        await db.replace_document(path.stem, digest, chunks)
        logger.info(
            "indexado: %s (%d fragmentos, %d tokens)", path.stem, len(chunks), usage.input_tokens
        )

    removed = sorted(set(stored) - current)
    if removed:
        await db.delete_documents(removed)
        logger.info("borrados: %s", ", ".join(removed))
    await db.get_engine().dispose()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    asyncio.run(ingest())
