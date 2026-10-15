"""Provider-neutral final-answer validation shared by both SDK runtimes."""
import json

from pydantic import BaseModel, ConfigDict, Field

from getinfo.application.contracts import Dataset


class ResearchAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    datasetClass: Dataset
    text: str = Field(min_length=1, max_length=30000)
    evidenceIds: list[str] = Field(max_length=50)
    sourceRefs: list[dict[str, str]] = Field(max_length=100)
    existingQuestionIds: list[str] = Field(max_length=50)
    proposalIds: list[str] = Field(max_length=50)
    analysisArtifactId: str = Field(min_length=1)
    limitations: list[str] = Field(default_factory=list, max_length=50)


def validate_answer(output, registry, audit):
    answer = ResearchAnswer.model_validate_json(output).model_dump()
    if answer["datasetClass"] != registry.service.dataset:
        raise ValueError("answer_dataset_mismatch")
    if set(answer["proposalIds"]) != set(audit.proposal_ids):
        raise ValueError("answer_proposal_provenance_mismatch")
    if not set(answer["evidenceIds"]) <= audit.evidence_ids:
        raise ValueError("answer_unread_evidence")
    if any(json.dumps(ref, sort_keys=True) not in audit.source_refs for ref in answer["sourceRefs"]):
        raise ValueError("answer_unread_source")
    if answer["analysisArtifactId"] not in audit.analysis_ids:
        raise ValueError("answer_absent_draft_analysis")
    if not set(answer["existingQuestionIds"]) <= audit.question_ids:
        raise ValueError("answer_unread_research_question")
    return answer
