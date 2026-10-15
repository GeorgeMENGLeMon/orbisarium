import jsonschema
import pytest


def test_codex_schema_is_closed_without_changing_reference_wire_shape():
    from getinfo.discovery.codex_answer import CodexResearchAnswer
    from getinfo.ai_tools.answers import ResearchAnswer

    schema = CodexResearchAnswer.model_json_schema()
    assert set(schema["required"]) == set(schema["properties"])
    for definition in schema["$defs"].values():
        if definition.get("type") == "object":
            assert definition["additionalProperties"] is False
            assert set(definition["required"]) == set(definition["properties"])
    payload = {"datasetClass": "grounded", "text": "Draft", "evidenceIds": [],
               "sourceRefs": [{"record": "primary", "path": "/title"},
                              {"record": "dated", "path": "/date", "transform": "day_date"}],
               "existingQuestionIds": [], "proposalIds": [], "analysisArtifactId": "actual-analysis", "limitations": []}
    jsonschema.validate(payload, schema)
    assert CodexResearchAnswer.model_validate(payload).model_dump() == ResearchAnswer.model_validate(payload).model_dump()


def test_native_failure_exports_only_error_code_not_reasoning_or_secret():
    from getinfo.discovery.codex_runtime import public_event

    event = public_event("turn/completed", {"turn": {"status": "failed", "error": {
        "message": '{"error":{"code":"invalid_json_schema","message":"secret-value-do-not-export"}}'}}})
    assert event == {"type": "runtime_failure", "code": "invalid_json_schema"}
