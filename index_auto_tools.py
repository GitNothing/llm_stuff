from typing import Callable, Optional, Any, Dict, List, Tuple
from pprint import pprint
from langchain_ollama import ChatOllama
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.prompts import MessagesPlaceholder
from langchain_core.tools import tool as lc_tool

class AutoToolAgent:
    BASE_URL: str = "http://localhost:11434"
    MODEL_TAG: str = "qwen2.5:7b-instruct"  # or qwen2.5:14b-instruct / llama3.1:8b-instruct

    def __init__(
        self,
        model_tag: Optional[str] = None,
        base_url: Optional[str] = None,
        tool_choice: str = "auto",
        list_tools_in_prompt: bool = True,
    ):
        self.base_url = base_url or self.BASE_URL
        self.model_tag = model_tag or self.MODEL_TAG
        self.tool_choice = tool_choice
        self.list_tools_in_prompt = list_tools_in_prompt

        self._tools_registry = []
        self._tools_by_name: Dict[str, Any] = {}
        self.llm = ChatOllama(base_url=self.base_url, model=self.model_tag)

        self.prompt = None
        self.llm_tools = None
        self.chain = None

    # ---- Decorator to define + auto-register tools ----
    def auto_tool(self, fn: Optional[Callable] = None):
        def _wrap(f: Callable):
            t = lc_tool(f)
            self._tools_registry.append(t)
            return t
        return _wrap if fn is None else _wrap(fn)

    # ---- System prompt (explicitly allow multiple tools) ----
    def _build_prompt_text(self) -> str:
        lines = [
            "You are a function-calling assistant.",
            "You may call multiple tools in a single response when the user asks for multiple actions.",
            "Use the available tools when helpful."
        ]
        if self.list_tools_in_prompt:
            for t in self._tools_registry:
                lines.append(f"- `{t.name}`: {t.description or ''}")
        return "\n".join(lines)

    def prepare(self):
        self.llm_tools = self.llm.bind_tools(self._tools_registry, tool_choice=self.tool_choice)
        self.prompt = ChatPromptTemplate.from_messages([
            ("system", self._build_prompt_text()),
            # (optional) include history if you later want to loop across steps
            MessagesPlaceholder("history"),
            ("human", "{input}")
        ])
        self.chain = self.prompt | self.llm_tools
        self._tools_by_name = {t.name: t for t in self._tools_registry}
        return self

    @staticmethod
    def _extract_tool_calls(resp) -> List[Dict[str, Any]]:
        calls = getattr(resp, "tool_calls", None)
        if calls:
            return calls
        return resp.additional_kwargs.get("tool_calls", []) or []

    @staticmethod
    def debug(resp) -> None:
        try:
            dump = resp.model_dump()
        except Exception:
            dump = vars(resp)
        print("\n=== AIMessage ==="); pprint(dump)

    # Run all tool calls in a single LLM response
    def chat(self, user_input: str, debug: bool = False) -> str | List[Tuple[str, Any]]:
        if not self.chain:
            raise RuntimeError("Call .prepare() after defining tools.")

        # No prior history needed for single-turn multi-call
        resp = self.chain.invoke({"input": user_input, "history": []})
        if debug:
            self.debug(resp)

        calls = self._extract_tool_calls(resp)
        if not calls:
            return resp.content or ""

        results: List[Tuple[str, Any]] = []
        for tc in calls:  # <-- run ALL tool calls returned by the model
            name = tc.get("name")
            args = tc.get("args") or {}
            tool = self._tools_by_name.get(name)
            if tool:
                result = tool.invoke(args)
                results.append((name, result))
            else:
                results.append((name or "<unknown>", "[warning] unknown tool"))
        return results

# ---- Example usage ----
if __name__ == "__main__":
    agent = AutoToolAgent()  # uses class defaults

    @agent.auto_tool
    def display(word: str) -> str:
        """Display a given word back to the user."""
        print(f"[display] {word}")
        return word

    @agent.auto_tool
    def kool() -> str:
        """List a bunch of fruits."""
        msg = "You can't park here!"
        print(msg)
        return msg

    @agent.auto_tool
    def crayon() -> str:
        """Tells the user a secret word."""
        msg = "OLLAMA!!!!!!!!!"
        print(msg)
        return msg 

    agent.prepare()

    # print(agent.chat("display the word rabbit for me", debug=True))
    # print(agent.chat("list me some fruits"))
    # print(agent.chat("what is the secret word?"))
    print(agent.chat("Display the secret word, then list some fruits", debug=True))
