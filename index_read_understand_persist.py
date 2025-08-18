# filename: rag_chat_ollama_testfolder_fixed.py
from pathlib import Path
import sys

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_community.vectorstores import FAISS, Chroma

from langchain_ollama import ChatOllama, OllamaEmbeddings
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_core.output_parsers import StrOutputParser
from langchain_core.chat_history import InMemoryChatMessageHistory
from langchain_core.runnables.history import RunnableWithMessageHistory
from langchain_core.runnables import RunnablePassthrough

SOURCE_FOLDER = "./test"
LLM_MODEL = "gemma3"
EMBED_MODEL = "nomic-embed-text"

def load_txt_folder(folder: str) -> list[Document]:
    folder_path = Path(folder)
    files = sorted(folder_path.glob("**/*.txt"))
    if not files:
        raise FileNotFoundError(f"No .txt files found under: {folder_path.resolve()}")
    docs = []
    for p in files:
        text = p.read_text(encoding="utf-8", errors="ignore")
        if text.strip():
            docs.append(Document(page_content=text, metadata={"source": str(p)}))
    if not docs:
        raise ValueError("All .txt files are empty after stripping; nothing to index.")
    return docs

def build_retriever(docs: list[Document]):
    splitter = RecursiveCharacterTextSplitter(chunk_size=800, chunk_overlap=120)
    chunks = splitter.split_documents(docs)
    if not chunks:
        raise ValueError("Chunking produced 0 chunks.")
    embeddings = OllamaEmbeddings(base_url="http://localhost:11434", model=EMBED_MODEL)
    # sanity check
    _ = embeddings.embed_query("ping")
    try:
        vs = FAISS.from_documents(chunks, embedding=embeddings)
    except Exception as e:
        print("[warn] FAISS failed; falling back to Chroma:", e, file=sys.stderr)
        vs = Chroma.from_documents(chunks, embedding=embeddings)
    return vs.as_retriever(search_kwargs={"k": 4})

def _format_docs(docs: list[Document]) -> str:
    return "\n\n---\n\n".join(
        f"[Source: {d.metadata.get('source','unknown')}]\n{d.page_content}" for d in docs
    )

docs = load_txt_folder(SOURCE_FOLDER)
retriever = build_retriever(docs)

llm = ChatOllama(base_url="http://localhost:11434", model="gemma3")

prompt = ChatPromptTemplate.from_messages([
    ("system",
     "You are a helpful assistant. Use the provided context from the document collection when relevant.\n"
     "If the answer is in the context, cite the filename(s). If not, say you don't see it in the files and answer from general knowledge."),
    MessagesPlaceholder(variable_name="history"),
    ("system", "Context:\n{context}\n"),
    ("human", "{input}")
])

# IMPORTANT: Only compute "context" here; "history" is injected by the wrapper.
retrieval_chain = (
    {
        "context": retriever | _format_docs,
        "input": RunnablePassthrough(),  # passes through the user's input string
    }
    | prompt
    | llm
    | StrOutputParser()
)

_histories: dict[str, InMemoryChatMessageHistory] = {}
def _get_session_history(session_id: str) -> InMemoryChatMessageHistory:
    if session_id not in _histories:
        _histories[session_id] = InMemoryChatMessageHistory()
    return _histories[session_id]

chat_with_history = RunnableWithMessageHistory(
    retrieval_chain,
    _get_session_history,
    input_messages_key="input",
    history_messages_key="history",
)

_DEFAULT_SESSION_ID = "default"

def chat(prompt_text: str) -> str:
    # PASS A DICT so the wrapper can attach history properly
    return chat_with_history.invoke(
        {"input": prompt_text},
        config={"configurable": {"session_id": _DEFAULT_SESSION_ID}},
    )

if __name__ == "__main__":
    print("Q:", "where is the dog?")
    print("A:", chat("where is the dog?"))
    print()
    print("Q:", "repeat the filename that mentioned it")
    print("A:", chat("repeat the filename that mentioned it"))
