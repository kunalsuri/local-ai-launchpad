"""Send one agent-shaped trace (plan -> tool -> LLM call) to a local MLflow server.

Uses only the mlflow-tracing package. No model is called: the LLM span is faked so the
experiment needs nothing but the server.
"""

import sys

import mlflow
from mlflow.entities import SpanType

uri = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5055"
mlflow.set_tracking_uri(uri)
mlflow.set_experiment("lab-agent-traces")


@mlflow.trace(span_type=SpanType.TOOL)
def search_docs(query: str) -> list:
    return ["doc-a", "doc-b"]


@mlflow.trace(span_type=SpanType.LLM)
def fake_llm(prompt: str) -> str:
    return "answer based on " + prompt[:20]


@mlflow.trace(span_type=SpanType.AGENT, name="agent_run")
def agent(question: str) -> str:
    docs = search_docs(question)
    return fake_llm(question + " " + ",".join(docs))


print(agent("what does the Guard log?"))
mlflow.flush_trace_async_logging()
print("sent")
