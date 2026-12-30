"""Records LLM calls that failed, even when a node caught the error itself."""

from langchain_core.callbacks import BaseCallbackHandler


class LLMErrorRecorder(BaseCallbackHandler):
    def __init__(self) -> None:
        self.errors: list[str] = []

    def on_llm_error(self, error: BaseException, **kwargs) -> None:
        # tool_use_failed is the model answering badly, so it stays a normal failed case
        if "tool_use_failed" not in str(error):
            self.errors.append(type(error).__name__)
