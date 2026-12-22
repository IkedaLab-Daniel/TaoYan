"""The model layer. Importing it turns off tracing, which LangChain could otherwise send elsewhere."""
import os

for _name in ("LANGSMITH_TRACING", "LANGSMITH_TRACING_V2", "LANGCHAIN_TRACING", "LANGCHAIN_TRACING_V2"):
    os.environ[_name] = "false"
