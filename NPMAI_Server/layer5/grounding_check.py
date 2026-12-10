"""
The concrete hallucination guardrail for the chat console (requirement:
"if the retrieved context doesn't contain data relevant to the
question, the response should say so rather than inventing numbers").

Two layers, deliberately in this order:
  1. PROMPT-LEVEL instruction (see prompt_templates.py) telling the
     model explicitly to say "I don't have data on that" rather than
     guess, when context is empty or doesn't cover the question.
  2. PROGRAMMATIC post-hoc check (this file): scans the model's response
     for any breaker_id/panel_id-shaped token, and flags (does NOT
     silently rewrite or block) any such token that wasn't in the
     retrieved context - i.e. the model mentioned a specific joint we
     never gave it data about, which is the single clearest, cheaply-
     detectable signature of a fabricated-detail hallucination in this
     domain.

Layer 1 alone is a request, not a guarantee - models don't always follow
instructions. Layer 2 doesn't require the model to comply with anything;
it's an independent, deterministic check against what data was ACTUALLY
retrieved. Flagged responses aren't discarded here (that decision -
retry, append a disclaimer, or just log for review - belongs to the
caller, chat_service.py) because a false positive (a joint ID appearing
in the model's response that happens to also appear in its OWN
system-prompt boilerplate, for instance) shouldn't silently eat a
perfectly good answer.
"""
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class GroundingCheckResult:
    ungrounded_ids: list[str]
    is_grounded: bool


_TOKEN_RE = re.compile(r"\b[a-zA-Z0-9]+(?:-[a-zA-Z0-9]+)+\b")


def _looks_like_joint_id(token: str, known_prefixes: set[str]) -> bool:
    """
    A token counts as joint-ID-shaped only if (1) it starts with the same
    word our real IDs start with ("panel-...", "brk-...") AND (2) another
    part of it contains a digit or is all capitals (like "GF"). The old
    check treated EVERY hyphenated word ("long-term", "high-risk", "24-hour")
    as a possible fake joint, so nearly every answer was flagged ungrounded.
    """
    parts = token.split("-")
    if parts[0].lower() not in known_prefixes:
        return False
    return any(any(c.isdigit() for c in p) or (p.isalpha() and p.isupper()) for p in parts[1:])


def check_grounding(response_text: str, known_ids: set[str], all_building_ids: set[str] | None = None) -> GroundingCheckResult:
    """
    known_ids: every panel_id and breaker_id that appeared in the context
    actually sent to the model for this call.
    all_building_ids: optionally, every ID in the building - used only to learn
    the naming style ("panel", "brk"), so a made-up ID is still recognised when
    the context sent to the model was empty.
    """
    known_lower = {i.lower() for i in known_ids}
    prefix_source = set(known_ids) | set(all_building_ids or ())
    known_prefixes = {i.split("-")[0].lower() for i in prefix_source if "-" in i}
    mentioned = set(_TOKEN_RE.findall(response_text))
    ungrounded = sorted(
        t for t in mentioned
        if t.lower() not in known_lower and _looks_like_joint_id(t, known_prefixes)
    )
    return GroundingCheckResult(ungrounded_ids=ungrounded, is_grounded=len(ungrounded) == 0)
