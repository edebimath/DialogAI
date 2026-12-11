"""Call session behaviour that needs no models: ordering of early input, LLM preload."""

import httpx

from app.flows.templates import template_graph
from app.runtime import providers
from app.runtime.providers import AgentSettings, LLMSettings, preload_llm
from app.runtime.session import CallSession
from app.trace.events import Tracer


class FakeWorker:
    def __init__(self, log):
        self.log = log

    async def queue_frame(self, frame):
        self.log.append(frame.messages[0]["content"])


class FakeFlowManager:
    def __init__(self, log):
        self.log, self.state = log, {}

    async def initialize(self, node):
        self.log.append("flow")


async def test_text_typed_before_the_greeting_waits_for_the_flow():
    log = []
    session = CallSession(template_graph("randevu"), AgentSettings(), Tracer(), mode="voice", webrtc_connection=object())
    session._worker, session._flow_manager = FakeWorker(log), FakeFlowManager(log)
    await session.send_user_text("merhaba")
    assert log == []
    await session._begin_flow()
    await session.send_user_text("cumartesi")
    assert log == ["flow", "merhaba", "cumartesi"]


async def test_preload_only_loads_ollama_models_and_never_fails_the_call(monkeypatch):
    requests = []

    def handler(request):
        requests.append((request.url.path, request.content))
        return httpx.Response(404)

    client = httpx.AsyncClient
    monkeypatch.setattr(
        providers.httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(handler), **kw)
    )
    await preload_llm(LLMSettings(provider="google", model="gemini-2.5-flash"))
    assert requests == []
    await preload_llm(LLMSettings(model="qwen3:8b"))
    assert requests == [("/api/generate", b'{"model":"qwen3:8b"}')]
