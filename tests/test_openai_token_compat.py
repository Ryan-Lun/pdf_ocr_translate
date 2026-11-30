import asyncio
from app.services.openai_config import create_chat_completion

def test_retries_only_unsupported_max_tokens():
    calls = []
    async def create(**kwargs):
        calls.append(kwargs)
        if 'max_tokens' in kwargs:
            raise ValueError("Unsupported parameter: 'max_tokens' is not supported with this model. Use 'max_completion_tokens' instead.")
        return 'ok'
    assert asyncio.run(create_chat_completion(create, model='deployment', max_tokens=4000)) == 'ok'
    assert calls == [{'model': 'deployment', 'max_tokens': 4000}, {'model': 'deployment', 'max_completion_tokens': 4000}]


def test_unrelated_error_is_not_retried():
    calls = []

    async def create(**kwargs):
        calls.append(kwargs)
        raise ValueError("other error")

    import pytest
    with pytest.raises(ValueError, match="other error"):
        asyncio.run(create_chat_completion(create, max_tokens=4000))
    assert len(calls) == 1


def test_structured_provider_error_is_retried():
    calls = []

    class ProviderError(Exception):
        body = {"code": "unsupported_parameter", "param": "max_tokens"}

    async def create(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            raise ProviderError()
        return "ok"

    assert asyncio.run(create_chat_completion(create, max_tokens=4000)) == "ok"
    assert calls[1] == {"max_completion_tokens": 4000}
