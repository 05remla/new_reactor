"""Lightweight OpenTelemetry/OpenInference file profiler for LangChain agent traces."""

import json
import threading
from pathlib import Path
from typing import Optional, Sequence, Union

from openinference.instrumentation.langchain import LangChainInstrumentor
from opentelemetry import trace
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import (
    SimpleSpanProcessor,
    SpanExporter,
    SpanExportResult,
)


class FileSpanExporter(SpanExporter):
    """Exports OpenTelemetry spans as single-line JSONL records to a file."""

    def __init__(self, path: Union[str, Path] = "traces/agent_traces.jsonl"):
        self.path = Path(path)
        self.enabled = True
        self._lock = threading.Lock()

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        """Write spans to the target JSONL file when enabled."""
        if not self.enabled or not spans:
            return SpanExportResult.SUCCESS

        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            lines = [
                json.dumps(json.loads(span.to_json()), ensure_ascii=False) + "\n"
                for span in spans
            ]
            with self._lock:
                with self.path.open("a", encoding="utf-8") as f:
                    f.writelines(lines)
            return SpanExportResult.SUCCESS
        except Exception as e:
            print(f"[Simple Profiler Warning] Failed to export spans: {e}")
            return SpanExportResult.FAILURE

    def shutdown(self) -> None:
        """Disable further exports on shutdown."""
        self.enabled = False


class SimpleProfiler:
    """Manages toggleable file-based LangChain tracing without an external server."""

    def __init__(self, log_path: Union[str, Path] = "traces/agent_traces.jsonl"):
        self.exporter = FileSpanExporter(log_path)
        self._processor_registered = False

    def _ensure_processor_registered(self) -> None:
        """Attach FileSpanExporter to the active TracerProvider once."""
        if self._processor_registered:
            return

        current_provider = trace.get_tracer_provider()
        if isinstance(current_provider, TracerProvider):
            provider = current_provider
        else:
            provider = TracerProvider()
            trace.set_tracer_provider(provider)

        provider.add_span_processor(SimpleSpanProcessor(self.exporter))
        self._processor_registered = True

    def start(self, log_path: Optional[Union[str, Path]] = None) -> Path:
        """Enable file tracing and instrument LangChain."""
        if log_path is not None:
            self.exporter.path = Path(log_path)

        self._ensure_processor_registered()
        self.exporter.enabled = True

        instrumentor = LangChainInstrumentor()
        if not getattr(instrumentor, "is_instrumented_by_opentelemetry", False):
            instrumentor.instrument()

        return self.exporter.path

    def stop(self, uninstrument: bool = True) -> None:
        """Disable file tracing and optionally uninstrument LangChain."""
        self.exporter.enabled = False
        if uninstrument:
            instrumentor = LangChainInstrumentor()
            if getattr(instrumentor, "is_instrumented_by_opentelemetry", False):
                instrumentor.uninstrument()
