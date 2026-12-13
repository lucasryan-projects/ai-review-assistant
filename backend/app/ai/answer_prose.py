"""Keep structured provenance out of manager-facing model text."""
import re


# A provider can duplicate its structured attribution at the end of a finding.
# Remove only complete annotations that match that finding's validated links.
_RESULT_SUFFIX = re.compile(r'\s*\bresult id:\s*(result:[\w-]+:\d+)\.?\s*$', re.I)
_SOURCE_SUFFIX = re.compile(r'\s*\[([^\[\]]+)\]\.?\s*$')
_TECHNICAL_TOKEN = re.compile(
    r'\b(?:[a-z][a-z0-9]*_[a-z0-9_]+|result:[\w-]+:\d+|[0-9a-f]{32})\b', re.I
)


def check_prose(text: str) -> str:
    if not text.strip() or _TECHNICAL_TOKEN.search(text):
        raise ValueError('technical_answer_text')
    return text


def finding_prose(text: str, citations: list[str], result_ids: list[str]) -> str:
    result = _RESULT_SUFFIX.search(text)
    if result and result[1] in result_ids:
        text = text[:result.start()]
    sources = _SOURCE_SUFFIX.search(text)
    if sources and all(ref.strip() in citations for ref in sources[1].split(',')):
        text = text[:sources.start()]
    return check_prose(text)
