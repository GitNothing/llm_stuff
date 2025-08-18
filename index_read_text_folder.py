import os
from langchain_ollama import ChatOllama
from langchain_community.document_loaders import TextLoader
from langchain.text_splitter import RecursiveCharacterTextSplitter
from langchain_community.vectorstores import Chroma
from langchain_community.embeddings import HuggingFaceEmbeddings
from langchain.chains import RetrievalQA

# Parameters
FOLDER_PATH = "test"   # folder containing your .txt files
MODEL_NAME = "gemma3"
BASE_URL = "http://localhost:11434"

def load_texts(folder_path):
    """Load all .txt files from folder."""
    docs = []
    for file in os.listdir(folder_path):
        if file.endswith(".txt"):
            loader = TextLoader(os.path.join(folder_path, file))
            docs.extend(loader.load())
    return docs

def main():
    # 1. Load all .txt documents
    docs = load_texts(FOLDER_PATH)

    # 2. Split into chunks for embedding
    text_splitter = RecursiveCharacterTextSplitter(chunk_size=1000, chunk_overlap=200)
    chunks = text_splitter.split_documents(docs)

    # 3. Create embeddings + vector store
    embeddings = HuggingFaceEmbeddings(model_name="sentence-transformers/all-MiniLM-L6-v2")
    vectorstore = Chroma.from_documents(chunks, embedding=embeddings)

    # 4. Setup Ollama LLM
    llm = ChatOllama(model=MODEL_NAME, base_url=BASE_URL)

    # 5. Create QA chain
    qa = RetrievalQA.from_chain_type(
        llm=llm,
        retriever=vectorstore.as_retriever(),
        chain_type="stuff"
    )

    # 6. Simple loop for user questions
    print("Ask me about the text files! Type 'exit' to quit.\n")
    while True:
        query = input("You: ")
        if query.lower() in ["exit", "quit"]:
            break
        answer = qa.run(query)
        print(f"AI: {answer}\n")

if __name__ == "__main__":
    main()
