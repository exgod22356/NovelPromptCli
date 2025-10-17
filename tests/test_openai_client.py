import logging

import httpx
import pytest

from novelpromptcli.openai_client import APIError, OpenAIClient


class FailingClient:
    def __init__(self, *args, **kwargs):
        pass

    def post(self, endpoint, json):
        raise httpx.RequestError("boom", request=httpx.Request("POST", "https://example.com"))

    def stream(self, method, endpoint, json):
        raise httpx.RequestError("boom", request=httpx.Request(method, "https://example.com"))

    def close(self):
        pass


@pytest.fixture(autouse=True)
def patch_httpx_client(monkeypatch):
    monkeypatch.setattr("novelpromptcli.openai_client.httpx.Client", FailingClient)


def test_generate_request_error_translates_to_api_error():
    client = OpenAIClient(api_key="test", api_base="https://example.com")
    with pytest.raises(APIError) as exc_info:
        client.generate(messages=[], model="gpt-test")
    assert "Network error" in str(exc_info.value)


def test_stream_request_error_translates_to_api_error():
    client = OpenAIClient(api_key="test", api_base="https://example.com")
    stream = client.generate(messages=[], model="gpt-test", stream=True)
    with pytest.raises(APIError) as exc_info:
        list(stream)  # exhaust generator to trigger request
    assert "Network error" in str(exc_info.value)


def test_generate_logs_request_and_response(monkeypatch, caplog):
    class SuccessfulClient:
        def __init__(self, *args, **kwargs):
            pass

        def post(self, endpoint, json):
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {"content": "hello", "role": "assistant"},
                            "finish_reason": "stop",
                            "index": 0,
                        }
                    ],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                },
                request=httpx.Request("POST", f"https://example.com{endpoint}"),
            )

        def stream(self, method, endpoint, json):
            raise AssertionError("stream should not be called")

        def close(self):
            pass

    monkeypatch.setattr("novelpromptcli.openai_client.httpx.Client", SuccessfulClient)
    caplog.set_level(logging.INFO, logger="novelpromptcli")

    client = OpenAIClient(api_key="test", api_base="https://example.com")
    response = client.generate(messages=[{"role": "user", "content": "hi"}], model="gpt-test")

    assert response.text == "hello"

    request_logs = [msg for msg in caplog.messages if "openai.request" in msg]
    response_logs = [msg for msg in caplog.messages if "openai.response" in msg]

    assert request_logs, "Expected request log entry"
    assert any("messages" in log for log in request_logs)
    assert response_logs, "Expected response log entry"
    assert any("choices" in log for log in response_logs)


def test_stream_generate_logs_chunks(monkeypatch, caplog):
    class MockStreamResponse:
        def __init__(self, lines):
            self._lines = lines

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def raise_for_status(self):
            return None

        def iter_lines(self):
            for line in self._lines:
                yield line

    class StreamingClient:
        def __init__(self, *args, **kwargs):
            pass

        def post(self, endpoint, json):
            raise AssertionError("post should not be called for streaming")

        def stream(self, method, endpoint, json):
            assert method == "POST"
            return MockStreamResponse(
                [
                    'data: {"choices": [{"delta": {"content": "Hello"}, "index": 0}]}',
                    'data: {"choices": [{"delta": {}, "finish_reason": "stop", "index": 0}]}',
                    "data: [DONE]",
                ]
            )

        def close(self):
            pass

    monkeypatch.setattr("novelpromptcli.openai_client.httpx.Client", StreamingClient)
    caplog.set_level(logging.INFO, logger="novelpromptcli")

    client = OpenAIClient(api_key="test", api_base="https://example.com")
    stream = client.generate(messages=[{"role": "user", "content": "hi"}], model="gpt-test", stream=True)
    chunks = list(stream)

    assert [chunk.text for chunk in chunks] == ["Hello"]

    stream_request_logs = [msg for msg in caplog.messages if "openai.stream_request" in msg]
    stream_chunk_logs = [msg for msg in caplog.messages if "openai.stream_chunk" in msg]
    stream_complete_logs = [msg for msg in caplog.messages if "openai.stream_complete" in msg]

    assert stream_request_logs, "Expected stream request log entry"
    assert any("payload" in log for log in stream_request_logs)
    assert stream_chunk_logs, "Expected stream chunk log entry"
    assert any("delta" in log for log in stream_chunk_logs)
    assert stream_complete_logs, "Expected stream completion log entry"
