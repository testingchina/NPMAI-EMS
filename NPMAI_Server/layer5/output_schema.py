"""
The structured JSON shape every audit/alert response must conform to,
per Layer 6/7's consumption contract. Validated with pydantic (already
used throughout this project for the same purpose - Layer 2's
TelemetryPayload - this is a validation library, not an LLM
orchestration framework, so it doesn't conflict with the "no wrappers"
requirement).
"""
import json
import logging
from typing import Optional

from pydantic import BaseModel, Field, ValidationError

logger = logging.getLogger(__name__)


class DiagnosticOutput(BaseModel):
    # Which joint this entry is about. null/missing = a building-wide summary.
    # audit_service.py checks these against the joints it actually sent to the
    # model and drops entries about joints that were never in the data.
    panel_id: Optional[str] = Field(default=None, max_length=64)
    breaker_id: Optional[str] = Field(default=None, max_length=64)
    title: str = Field(..., min_length=1, max_length=200)
    severity: str = Field(..., pattern="^(healthy|minor|intermediate|serious|emergency)$")
    plain_language_explanation: str = Field(..., min_length=1)
    recommended_action: str = Field(..., min_length=1)
    confidence: float = Field(..., ge=0.0, le=1.0)


def _extract_json(raw_text: str):
    """json.loads that also copes with markdown fences and stray text around
    the JSON (models do this even when told not to). Returns None on failure."""
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        if cleaned.lower().startswith("json"):
            cleaned = cleaned[4:]
        cleaned = cleaned.strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass
    # Last resort: take the outermost [...] or {...} block.
    for open_ch, close_ch in (("[", "]"), ("{", "}")):
        start, end = cleaned.find(open_ch), cleaned.rfind(close_ch)
        if start != -1 and end > start:
            try:
                return json.loads(cleaned[start:end + 1])
            except json.JSONDecodeError:
                continue
    return None


def parse_diagnostic_outputs(raw_text: str) -> list[DiagnosticOutput]:
    """
    Accepts EITHER a single JSON object OR a JSON array of them - the audit
    prompt allows both ("a single JSON object, or, if multiple joints need
    reporting, a JSON array"). The old single-object-only parser threw away
    the entire audit exactly when several joints had problems. Valid entries
    are kept even if a sibling entry is malformed. Never raises; returns []
    when nothing usable was found.
    """
    data = _extract_json(raw_text)
    if data is None:
        logger.warning("LLM output was not valid JSON. Raw text was: %s", raw_text[:1000])
        return []
    items = data if isinstance(data, list) else [data]
    outputs: list[DiagnosticOutput] = []
    for item in items:
        try:
            outputs.append(DiagnosticOutput.model_validate(item))
        except ValidationError as exc:
            logger.warning("Dropping one malformed LLM diagnostic entry: %s | entry: %s", exc, str(item)[:500])
    return outputs


def parse_diagnostic_output(raw_text: str) -> Optional[DiagnosticOutput]:
    """Single-entry convenience wrapper (first valid entry or None), kept for
    callers that only ever expect one result."""
    outputs = parse_diagnostic_outputs(raw_text)
    return outputs[0] if outputs else None
