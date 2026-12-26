"""Stand-in for the Groq model, so tests run offline."""


class FakeLLM:
    def __init__(self, result):
        self.result = result

    def with_structured_output(self, schema):
        return self

    def invoke(self, messages):
        return self.result