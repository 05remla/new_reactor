import sys
import os

# Ensure the project directory is in the path
sys.path.append("/home/leo/.pyvirtenvs/new_reactor")

from toolz import analyze_journal_logs

def test_analyze_journal_logs_basic():
    result = analyze_journal_logs(query="Check for errors", journalctl_args=["-b", "-p", "err", "-n", "20"], start_chunk=1, max_chunks=2)
    assert "--- Chunk 1" in result
    assert "--- SYSTEM MESSAGE ---" in result

def test_analyze_journal_logs_with_query():
    result = analyze_journal_logs(query="kernel", journalctl_args=["-b", "-n", "50"])
    assert "--- Chunk 1" in result
    assert "kernel" in result.lower()

def test_analyze_journal_logs_string_args():
    result = analyze_journal_logs(journalctl_args="-b -n 10")
    assert "--- Chunk 1" in result

def test_analyze_journal_logs_json_sanitized():
    # Ensure -o json is safely converted to short-iso without dumping raw __CURSOR fields
    result = analyze_journal_logs(journalctl_args=["-b", "-n", "5", "-o", "json"])
    assert "--- Chunk 1" in result
    assert "__CURSOR" not in result

def test_analyze_journal_logs_defaults():
    # Calling with no arguments should default to current boot without exploding
    result = analyze_journal_logs()
    assert "--- Chunk 1" in result

if __name__ == "__main__":
    print("Testing analyze_journal_logs...")
    test_analyze_journal_logs_basic()
    test_analyze_journal_logs_with_query()
    test_analyze_journal_logs_string_args()
    test_analyze_journal_logs_json_sanitized()
    test_analyze_journal_logs_defaults()
    print("All tests passed successfully!")
