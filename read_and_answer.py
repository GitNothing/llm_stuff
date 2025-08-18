from __future__ import annotations
from pathlib import Path
from typing import List, Dict, Tuple
import hashlib
import sqlite3
import time
import json
import logging

from langchain_ollama import ChatOllama, OllamaEmbeddings
from langchain_community.vectorstores import FAISS
from langchain_community.document_loaders import PyPDFLoader
from langchain.text_splitter import RecursiveCharacterTextSplitter
from langchain_core.documents import Document
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import Runnable
from langchain_core.output_parsers import StrOutputParser
from shared import get_env_value

# -----------------------------
# Config
# -----------------------------
BASE_URL = get_env_value("BASE_URL", default="http://localhost:11434")
LLM_MODEL = get_env_value("LLM_MODEL", default="gemma3")
EMBED_MODEL = get_env_value("EMBED_MODEL", default="nomic-embed-text")

CHUNK_SIZE = 1200
CHUNK_OVERLAP = 150
TOP_K = 4

INDEX_ROOT = Path("indexes")
SHARD_DIR = INDEX_ROOT / "shards"  # per-content-hash FAISS shards
DB_PATH = INDEX_ROOT / "ingest.db"  # tracks processed content hashes
INDEX_ROOT.mkdir(parents=True, exist_ok=True)
SHARD_DIR.mkdir(parents=True, exist_ok=True)

# -----------------------------
# Logging (toggle VERBOSE to silence)
# -----------------------------
VERBOSE = True
_log = logging.getLogger("rag")
_handler = logging.StreamHandler()
_handler.setFormatter(logging.Formatter("%(message)s"))
_log.addHandler(_handler)
_log.setLevel(logging.INFO if VERBOSE else logging.WARNING)


def log(msg: str):
    if VERBOSE:
        _log.info(msg)


# -----------------------------
# LLM / Embeddings / Prompt
# -----------------------------
llm = ChatOllama(model=LLM_MODEL, base_url=BASE_URL, temperature=0.2)
embeddings = OllamaEmbeddings(model=EMBED_MODEL, base_url=BASE_URL)

SYSTEM_PROMPT = """You are a helpful assistant. Use ONLY the provided context to answer.
If the answer can't be found in the context, say you don't see it."""
PROMPT_TMPL = ChatPromptTemplate.from_messages(
    [
        ("system", SYSTEM_PROMPT),
        ("human", "Question: {question}\n\nContext:\n{context}"),
    ]
)


# -----------------------------
# DB (tiny SQLite)
# -----------------------------
def _db_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS files (
            content_hash TEXT PRIMARY KEY,
            size INTEGER,
            mtime REAL,
            first_path TEXT,
            created_at REAL
        )
    """
    )
    return conn


def _db_has_hash(h: str) -> bool:
    with _db_conn() as c:
        row = c.execute("SELECT 1 FROM files WHERE content_hash=?", (h,)).fetchone()
        return row is not None


def _db_insert_hash(h: str, size: int, mtime: float, path: str):
    with _db_conn() as c:
        c.execute(
            "INSERT OR IGNORE INTO files(content_hash, size, mtime, first_path, created_at) VALUES(?,?,?,?,?)",
            (h, size, mtime, path, time.time()),
        )


# -----------------------------
# Utilities
# -----------------------------
def _hash_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _file_bytes_and_stat(p: Path) -> Tuple[bytes, int, float]:
    data = p.read_bytes()
    st = p.stat()
    return data, st.st_size, st.st_mtime


def _split_docs(docs: List[Document]) -> List[Document]:
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=CHUNK_SIZE,
        chunk_overlap=CHUNK_OVERLAP,
    )
    return splitter.split_documents(docs)


def _load_txt(filepath: Path) -> List[Document]:
    text = filepath.read_text(encoding="utf-8", errors="ignore")
    return [Document(page_content=text, metadata={"source": str(filepath)})]


def _load_pdf(filepath: Path) -> List[Document]:
    loader = PyPDFLoader(str(filepath))
    return loader.load()  # page-aware docs


def _load_file_docs(filepath: Path) -> List[Document]:
    if filepath.suffix.lower() == ".txt":
        return _load_txt(filepath)
    elif filepath.suffix.lower() == ".pdf":
        return _load_pdf(filepath)
    else:
        raise ValueError(f"Unsupported file type: {filepath.suffix}")


def _format_docs(docs: List[Document]) -> str:
    out = []
    for d in docs:
        src = d.metadata.get("source", "unknown")
        page = d.metadata.get("page", None)
        tag = f"{src}#page={page}" if page is not None else src
        out.append(f"[{tag}] {d.page_content}")
    return "\n\n---\n\n".join(out)


def _retrieval_chain(vs: FAISS) -> Runnable:
    retriever = vs.as_retriever(search_kwargs={"k": TOP_K})
    chain: Runnable = (
        {
            "context": (lambda x: x["question"]) | retriever | _format_docs,
            "question": lambda x: x["question"],
        }
        | PROMPT_TMPL
        | llm
        | StrOutputParser()
    )
    return chain


# -----------------------------
# Shard building & reuse
# -----------------------------
def _shard_path_for_hash(content_hash: str) -> Path:
    return SHARD_DIR / f"vec_{content_hash}"


def _build_shard_for_file(filepath: Path, content_hash: str) -> FAISS:
    """Embed & persist a shard for this file's content hash, then record in DB."""
    log(f'NEW  {content_hash[:8]}  Embedding "{filepath}" …')
    docs = _load_file_docs(filepath)
    # annotate docs with the canonical hash (for provenance)
    for d in docs:
        d.metadata["content_hash"] = content_hash
        d.metadata.setdefault("canonical_source", str(filepath))
    chunks = _split_docs(docs)
    log(f"     chunks: {len(chunks)}")
    vs = FAISS.from_documents(chunks, embedding=embeddings)
    shard_dir = _shard_path_for_hash(content_hash)
    shard_dir.mkdir(parents=True, exist_ok=True)
    vs.save_local(str(shard_dir))
    _, size, mtime = _file_bytes_and_stat(filepath)
    _db_insert_hash(content_hash, size, mtime, str(filepath))
    return vs


def _load_or_build_shard(filepath: Path, content_hash: str) -> FAISS:
    shard_dir = _shard_path_for_hash(content_hash)
    if shard_dir.exists() and _db_has_hash(content_hash):
        log(
            f'SKIP {content_hash[:8]}  Already processed, reusing shard for "{filepath}"'
        )
        return FAISS.load_local(
            folder_path=str(shard_dir),
            embeddings=embeddings,
            allow_dangerous_deserialization=True,
        )
    return _build_shard_for_file(filepath, content_hash)


# -----------------------------
# Per-file answer (single shard)
# -----------------------------
def _content_hash_for_file(filepath: Path) -> str:
    data, _, _ = _file_bytes_and_stat(filepath)
    return _hash_bytes(data)


def answer_about_file(prompt: str, filepath: str) -> str:
    """Answer using ONLY the specified .txt or .pdf file; prints new/skip events."""
    fp = Path(filepath).resolve()
    h = _content_hash_for_file(fp)
    log(f'FILE query → "{fp}" (hash {h[:8]})')
    vs = _load_or_build_shard(fp, h)
    chain = _retrieval_chain(vs)
    return chain.invoke({"question": prompt})


# -----------------------------
# Folder index (merge shards)
# -----------------------------
def _folder_manifest_path(folder_index_dir: Path) -> Path:
    return folder_index_dir / "manifest.json"


def _current_folder_hashes(folder: Path) -> List[Tuple[str, str]]:
    hashes: List[Tuple[str, str]] = []
    for f in sorted(folder.glob("*")):
        if f.is_file() and f.suffix.lower() in (".txt", ".pdf"):
            h = _content_hash_for_file(f)
            hashes.append((h, str(f.resolve())))
    return hashes


def _build_index_from_hashes(hashes: List[Tuple[str, str]]) -> FAISS:
    base_vs = None
    for h, path in hashes:
        shard_vs = _load_or_build_shard(Path(path), h)
        if base_vs is None:
            base_vs = shard_vs
        else:
            log(f"MERGE {h[:8]}  Into folder index")
            base_vs.merge_from(shard_vs)
    return base_vs


def _save_folder_index(
    vs: FAISS, folder_index_dir: Path, hashes: List[Tuple[str, str]]
):
    folder_index_dir.mkdir(parents=True, exist_ok=True)
    vs.save_local(str(folder_index_dir))
    _folder_manifest_path(folder_index_dir).write_text(
        json.dumps({"hashes": [h for h, _ in hashes]}, indent=2), encoding="utf-8"
    )


def _load_folder_index(folder_index_dir: Path) -> FAISS:
    return FAISS.load_local(
        folder_path=str(folder_index_dir),
        embeddings=embeddings,
        allow_dangerous_deserialization=True,
    )


def _ensure_index_for_folder(folder: Path) -> FAISS:
    """
    Persist a folder-scoped FAISS index that is the union of its files' shards.
    Prints whether it was reused, rebuilt, or incrementally updated.
    """
    folder = folder.resolve()
    stable_dir = (
        INDEX_ROOT / f"folder_{hashlib.sha1(str(folder).encode()).hexdigest()[:12]}"
    )
    manifest = _folder_manifest_path(stable_dir)
    current_hashes = _current_folder_hashes(folder)
    current_set = {h for h, _ in current_hashes}

    if stable_dir.exists() and manifest.exists():
        vs = _load_folder_index(stable_dir)
        prev = json.loads(manifest.read_text(encoding="utf-8"))
        prev_set = set(prev.get("hashes", []))

        if current_set == prev_set:
            log(f'FOLDER no change → "{folder}" (using cached index)')
            return vs

        removed = prev_set - current_set
        added = current_set - prev_set

        if removed:
            log(f'FOLDER rebuild → "{folder}" (files removed → full rebuild)')
            vs = _build_index_from_hashes(current_hashes)
            _save_folder_index(vs, stable_dir, current_hashes)
            return vs

        if added:
            log(f'FOLDER add → "{folder}" (merging {len(added)} new shard(s))')
            for h, p in current_hashes:
                if h in added:
                    shard_vs = _load_or_build_shard(Path(p), h)
                    vs.merge_from(shard_vs)
            _save_folder_index(vs, stable_dir, current_hashes)
            return vs

    # First build
    if not current_hashes:
        raise FileNotFoundError(f"No .txt or .pdf files found in: {folder}")
    log(f'FOLDER build → "{folder}" (initial index, {len(current_hashes)} shard(s))')
    vs = _build_index_from_hashes(current_hashes)
    _save_folder_index(vs, stable_dir, current_hashes)
    return vs


def answer_about_all(prompt: str, folder: str) -> str:
    """Answer using ALL .txt/.pdf files in the folder; prints build/skip/add info."""
    vs = _ensure_index_for_folder(Path(folder))
    chain = _retrieval_chain(vs)
    return chain.invoke({"question": prompt})


# if __name__ == "__main__":
#     # Single file (PDF or TXT)
#     print(answer_about_file("What is the warranty period?", "test\\test2.txt"))

#     # All files in folder
#     print(answer_about_all("Why did the dog leave?", "test"))

#     print(
#         answer_about_file(
#             "What should I do if I need to route cables?",
#             "test\\Camera_Installation_Guide.pdf",
#         )
#     )

#     # All files in folder
#     #     print(answer_about_file("Suggest 5 questions that people might have relating to this installation instruction. Return your response only as JSON without any descriptions.", "test\\Camera_Installation_Guide.pdf"))
#     pass
