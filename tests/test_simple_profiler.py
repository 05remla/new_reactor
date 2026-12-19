import json
from unittest.mock import MagicMock, patch

from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SpanExportResult

from simple_profiler import FileSpanExporter, SimpleProfiler


def test_file_span_exporter_writes_jsonl_when_enabled(tmp_path):
    trace_file = tmp_path / "traces" / "agent_traces.jsonl"
    exporter = FileSpanExporter(trace_file)

    span = MagicMock()
    span.to_json.return_value = '{\n  "name": "ChatOpenAI",\n  "context": {"trace_id": "0x123"}\n}'

    result = exporter.export([span])
    assert result == SpanExportResult.SUCCESS
    assert trace_file.exists()

    lines = trace_file.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    parsed = json.loads(lines[0])
    assert parsed["name"] == "ChatOpenAI"
    assert parsed["context"]["trace_id"] == "0x123"


def test_file_span_exporter_skips_when_disabled(tmp_path):
    trace_file = tmp_path / "traces" / "agent_traces.jsonl"
    exporter = FileSpanExporter(trace_file)
    exporter.enabled = False

    span = MagicMock()
    result = exporter.export([span])
    assert result == SpanExportResult.SUCCESS
    assert not trace_file.exists()
    span.to_json.assert_not_called()


def test_simple_profiler_start_and_stop_lifecycle(tmp_path):
    trace_file = tmp_path / "agent_traces.jsonl"
    profiler = SimpleProfiler(trace_file)

    mock_provider = TracerProvider()
    mock_instrumentor = MagicMock()
    mock_instrumentor.is_instrumented_by_opentelemetry = False

    with patch("simple_profiler.trace.get_tracer_provider", return_value=mock_provider), \
         patch("simple_profiler.LangChainInstrumentor", return_value=mock_instrumentor):
        out_path = profiler.start()
        assert out_path == trace_file
        assert profiler.exporter.enabled is True
        assert profiler._processor_registered is True
        mock_instrumentor.instrument.assert_called_once()

        # Simulate already instrumented on stop
        mock_instrumentor.is_instrumented_by_opentelemetry = True
        profiler.stop(uninstrument=True)
        assert profiler.exporter.enabled is False
        mock_instrumentor.uninstrument.assert_called_once()

        # Starting again with a new log_path switches the target file
        second_file = tmp_path / "agent_traces_20261218_084606.jsonl"
        mock_instrumentor.is_instrumented_by_opentelemetry = False
        out_path_2 = profiler.start(log_path=second_file)
        assert out_path_2 == second_file
        assert profiler.exporter.path == second_file
        assert profiler.exporter.enabled is True
