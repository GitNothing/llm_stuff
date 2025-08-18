import os
import hashlib
from typing import Dict, List, Tuple

from langchain_ollama import ChatOllama
from langchain_community.document_loaders import TextLoader
from langchain.text_splitter import RecursiveCharacterTextSplitter
from langchain_community.vectorstores import Chroma
from langchain_community.embeddings import HuggingFaceEmbeddings
from langchain.chains import RetrievalQA
from langchain_core.documents import Document

# -----------------
# Parameters
# -----------------
FOLDER_PATH = "test"  # folder containing .txt files
MODEL_NAME = "gemma3"
BASE_URL = "http://localhost:11434"
EMBED_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
CHUNK_SIZE = 1000
CHUNK_OVERLAP = 200


def _collection_name(s: str) -> str:
    """Stable, Chroma-safe collection name from a string (e.g., a filepath)."""
    h = hashlib.sha1(s.encode("utf-8")).hexdigest()[:16]
    return f"lc_{h}"


def load_texts(folder_path: str) -> Dict[str, List[Document]]:
    """Return {filepath: [Document, ...]} for every .txt in folder."""
    docs_by_path: Dict[str, List[Document]] = {}
    for file in os.listdir(folder_path):
        if file.endswith(".txt"):
            path = os.path.join(folder_path, file)
            loader = TextLoader(path, encoding="utf-8")
            docs = loader.load()
            docs_by_path[path] = docs
    return docs_by_path


def split_docs(docs: List[Document]) -> List[Document]:
    # Filter out totally empty docs to avoid phantom answers
    docs = [d for d in docs if d.page_content and d.page_content.strip()]
    if not docs:
        return []
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=CHUNK_SIZE, chunk_overlap=CHUNK_OVERLAP
    )
    chunks = splitter.split_documents(docs)
    # And filter again after splitting
    return [c for c in chunks if c.page_content and c.page_content.strip()]


def make_vectorstore(chunks: List[Document], *, collection_name: str) -> Chroma:
    embeddings = HuggingFaceEmbeddings(model_name=EMBED_MODEL)
    # Unique collection_name ensures isolation between files
    return Chroma.from_documents(
        chunks,
        embedding=embeddings,
        collection_name=collection_name,
        # optional: persist_directory=f".chroma/{collection_name}",  # uncomment to persist
    )


def make_llm() -> ChatOllama:
    return ChatOllama(model=MODEL_NAME, base_url=BASE_URL)


def make_qa(vectorstore: Chroma) -> RetrievalQA:
    return RetrievalQA.from_chain_type(
        llm=make_llm(),
        retriever=vectorstore.as_retriever(),
        chain_type="stuff",
    )


def build_indexes(folder_path: str) -> Tuple[Chroma | None, Dict[str, Chroma]]:
    docs_by_path = load_texts(folder_path)

    # Global index
    all_docs: List[Document] = []
    for lst in docs_by_path.values():
        all_docs.extend(lst)
    global_chunks = split_docs(all_docs)
    global_index = (
        make_vectorstore(global_chunks, collection_name=_collection_name("GLOBAL"))
        if global_chunks
        else None
    )

    # Per-file indexes
    per_file_index: Dict[str, Chroma] = {}
    for path, docs in docs_by_path.items():
        chunks = split_docs(docs)
        if chunks:
            per_file_index[path] = make_vectorstore(
                chunks, collection_name=_collection_name(path)
            )
        # If no chunks, we simply omit the file from the index map

    return global_index, per_file_index


class QAService:
    def __init__(self, folder_path: str = FOLDER_PATH):
        global_index, per_file_index = build_indexes(folder_path)
        self.qa_all = make_qa(global_index) if global_index else None
        self.qa_files: Dict[str, RetrievalQA] = {}
        for path, vs in per_file_index.items():
            self.qa_files[path] = make_qa(vs)
        self._indexed_paths = set(self.qa_files.keys())

    def answer_about_all(self, prompt: str) -> str:
        if not self.qa_all:
            return "No documents were found to build a global index."
        return self.qa_all.run(prompt)

    def answer_about_file(self, prompt: str, filepath: str) -> str:
        # Normalize the incoming path to the same style used at build time
        filepath = os.path.normpath(filepath)
        qa = self.qa_files.get(filepath)
        if not qa:
            # If the file exists but wasn't indexed, it's empty or whitespace-only
            if os.path.exists(filepath):
                return f"'{filepath}' has no usable content (empty or whitespace), so I can’t answer from it."
            available = "\n".join(sorted(self._indexed_paths)) or "(none)"
            return (
                f"File not indexed or not found: {filepath}\n\n"
                f"Available indexed files:\n{available}"
            )

        # Extra safety: if retriever returns nothing, return a clear message
        docs = qa.retriever.get_relevant_documents(prompt)
        if not docs:
            return f"No relevant content found in '{filepath}'."

        return qa.run(prompt)


# --- simple demo ---
def main():
    svc = QAService("test")
    print(svc.answer_about_all("Summarize the main themes."))
    print("NEXT")
    print(svc.answer_about_file("What does it say about dogs?", "test\\test2.txt"))


if __name__ == "__main__":
    main()
