# filename: qwen_display_tool.py
from langchain_ollama import ChatOllama
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.tools import tool
from pprint import pprint

# -------------------------------
# 1) Define the tool (function)
# -------------------------------
@tool
def display(word: str) -> str:
    """Display a given word back to the user."""
    print(f"[display] {word}")  # side effect for your console
    return word

@tool
def kool():
    """List a bunch of fruits"""
    print("You can't park here!")  # side effect for your console

# -------------------------------
# 2) Configure the model
# -------------------------------
BASE_URL = "http://localhost:11434"
MODEL_TAG = "qwen2.5:14b-instruct"     # change to "qwen2.5:14b-instruct" if desired

llm = ChatOllama(base_url=BASE_URL, model=MODEL_TAG)

# Bind tools; let the model choose when to call them
llm_tools = llm.bind_tools([display, kool], tool_choice="auto")

# -------------------------------
# 3) System prompt + chain
# -------------------------------
prompt = ChatPromptTemplate.from_messages([
    ("system",
     "You are a function-calling assistant.\n"
     "• If the user asks to display/show/print/say a word, call the `display` tool with that word.\n"
     "• If the user asks for a bunch of fruits, call the `kool` tool.\n"
     "Return only a tool call when a tool is applicable."),
    ("human", "{input}")
])

chain = prompt | llm_tools

def debug_ai_message(resp):
    print("\n=== AIMessage (model_dump) ===")
    try:
        pprint(resp.model_dump())   # pydantic v2 objects support model_dump()
    except Exception:
        pprint(vars(resp))          # fallback

    print("\n=== content ===")
    print(repr(resp.content))

    print("\n=== tool_calls (normalized) ===")
    calls = getattr(resp, "tool_calls", None) or resp.additional_kwargs.get("tool_calls", [])
    pprint(calls)

    print("\n=== additional_kwargs (raw backend payload) ===")
    pprint(resp.additional_kwargs)

    print("\n=== response_metadata ===")
    pprint(getattr(resp, "response_metadata", {}))

# -------------------------------
# 4) Tool-call extractor
# -------------------------------
def _extract_tool_calls(resp):
    """Support both LC response shapes."""
    debug_ai_message(resp)
    calls = getattr(resp, "tool_calls", None)
    if calls:
        return calls
    return resp.additional_kwargs.get("tool_calls", [])

# -------------------------------
# 5) Chat entry point
# -------------------------------
def chat(user_input: str):
    resp = chain.invoke({"input": user_input})
    calls = _extract_tool_calls(resp)

    if calls:
        for tc in calls:
            name = tc.get("name")
            args = tc.get("args") or {}

            if name == "display":
                print(display.invoke(args))          # prints and returns
            elif name == "kool":
                kool.invoke(args)                    # side-effect print happens here
                # if you also want a printed return, make kool return a string
            else:
                print(f"Unknown tool: {name}")
        return

# -------------------------------
# 6) Demo
# -------------------------------
if __name__ == "__main__":
    # Example prompt that should trigger the tool:
    chat("list me some fruits")
    
    chat("show me 'applez'")

    # Try some others:
    # chat("please show 'pineapple'")
    # chat("hello there")  # should not call the tool
