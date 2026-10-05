from types import SimpleNamespace

from app.services import glossary_classifier, state


def _configured_classifier(monkeypatch):
    monkeypatch.setattr(state, "OPENAI_API_KEY", "test-key")
    monkeypatch.setattr(state, "AZURE_BASE_URL", "https://example.test/openai/v1/")
    monkeypatch.setattr(state, "WORD_TRANSLATE_MODEL", "word-translate-deployment")


def _response(content: str):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
    )


def test_classifier_returns_allowlisted_ai_result(monkeypatch):
    _configured_classifier(monkeypatch)
    calls = []

    class Client:
        chat = SimpleNamespace(
            completions=SimpleNamespace(
                create=lambda **kwargs: calls.append(kwargs) or _response(
                    '{"suggested_validation_type":"reference_only","reason":"一般用語。"}'
                )
            )
        )

    result = glossary_classifier.classify_single_entry(
        source_term="作業",
        target_term="Operation",
        source_lang="zh",
        target_lang="en",
        library_name="品保部",
        department_code="QA",
        client_factory=Client,
    )

    assert result == {
        "validation_type": "lexical_required",
        "classification_source": "ai",
        "classification_status": "succeeded",
        "suggested_validation_type": "lexical_required",
        "classification_reason": "一般用語。",
        "classifier_model": "word-translate-deployment",
    }
    assert calls[0]["model"] == "word-translate-deployment"
    assert calls[0]["temperature"] == 0
    prompt = calls[0]["messages"][0]["content"]
    assert "include its standard plural form" in prompt
    assert "Do not suggest capitalization-only differences" in prompt
    assert "standardization" in prompt
    assert "Precaution may suggest precautions and precautionary" in prompt


def test_classifier_invalid_response_retries_then_uses_safe_lexical_fallback(monkeypatch):
    _configured_classifier(monkeypatch)
    attempts = []

    class Client:
        chat = SimpleNamespace(
            completions=SimpleNamespace(
                create=lambda **kwargs: attempts.append(kwargs) or _response("not-json")
            )
        )

    result = glossary_classifier.classify_single_entry(
        source_term="腐蝕",
        target_term="Corrosion",
        source_lang="zh",
        target_lang="en",
        library_name="品保部",
        department_code="QA",
        client_factory=Client,
    )

    assert len(attempts) == 2
    assert result["validation_type"] == "lexical_required"
    assert result["classification_source"] == "fallback"
    assert result["classification_status"] == "failed"
    assert result["suggested_validation_type"] is None


def test_classifier_without_azure_configuration_does_not_create_client(monkeypatch):
    monkeypatch.setattr(state, "OPENAI_API_KEY", "")
    monkeypatch.setattr(state, "AZURE_BASE_URL", "")
    monkeypatch.setattr(state, "WORD_TRANSLATE_MODEL", "")

    result = glossary_classifier.classify_single_entry(
        source_term="腐蝕",
        target_term="Corrosion",
        source_lang="zh",
        target_lang="en",
        library_name="品保部",
        department_code="QA",
        client_factory=lambda: (_ for _ in ()).throw(AssertionError("must not create client")),
    )

    assert result["validation_type"] == "lexical_required"
    assert result["classification_source"] == "fallback"
    assert result["classification_status"] == "failed"

def test_classifier_returns_bounded_variant_suggestions(monkeypatch):
    _configured_classifier(monkeypatch)

    class Client:
        chat = SimpleNamespace(
            completions=SimpleNamespace(
                create=lambda **kwargs: _response(
                    "{\"suggested_validation_type\":\"lexical_required\",\"reason\":\"可接受詞形變化\",\"suggested_variants\":[{\"term\":\"records\",\"kind\":\"inflection\"},{\"term\":\"recorded\",\"kind\":\"inflection\"},{\"term\":\"define\",\"kind\":\"derivation\"},{\"term\":\"log\",\"kind\":\"unsupported\"}]}"
                )
            )
        )

    result = glossary_classifier.classify_single_entry(
        source_term="紀錄",
        target_term="Record",
        source_lang="zh",
        target_lang="en",
        library_name="品保部",
        department_code="QA",
        client_factory=Client,
    )

    assert result["suggested_variants"] == [{"term": "records", "kind": "inflection"}, {"term": "recorded", "kind": "inflection"}, {"term": "define", "kind": "derivation"}]
