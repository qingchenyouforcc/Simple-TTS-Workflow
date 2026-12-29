"""Map evidence to a verdict and a separate, conservative automation action."""
from dataclasses import asdict

from .models import Comparison, Finding


def _report(status, action, findings, **details):
    return dict(status=status, action=action, findings=[asdict(f) for f in findings],
                issues=[f.message for f in findings], **details)


def incomplete(finding: Finding, **details):
    """An unusable recording can warrant regeneration. A model failure cannot."""
    if finding.code in {"asr", "dictionary"}:
        return _report("unavailable", "retry_review", [finding], **details)
    if finding.code in {"silent", "too_short"}:
        return _report("error", "retry", [finding], **details)
    return _report("error" if finding.code == "decode" else "check", "listen", [finding], **details)


def signal_requires_retry(result: Comparison, signal: list[Finding]):
    return any(f.code in {"loop", "little_speech"} or (f.code == "cut" and result.tail_missing)
               for f in signal)


def needs_confirmation(result: Comparison, signal: list[Finding]):
    if signal_requires_retry(result, signal):
        return False
    return result.critical or any(f.code in {"delete", "repeat"} for f in result.findings)


def decide(result: Comparison, signal: list[Finding], speaker, confirmation=None):
    findings = list(signal)
    if speaker.get("similarity", 1) < 0.45:
        findings.append(Finding("speaker", "音色相似度偏低，请与参考音频对听"))
    findings.extend(result.findings)
    truncated = result.tail_missing and any(f.code == "cut" for f in signal)
    critical = result.critical or truncated
    if not findings:
        return _report("pass", "accept", findings)
    status = "error" if critical else "check"
    if signal_requires_retry(result, signal):
        return _report(status, "retry", findings)
    if needs_confirmation(result, signal):
        if confirmation is not None and confirmation.differences == result.differences:
            return _report(status, "retry", findings, retry_signature=result.differences, verified=True)
        findings.append(Finding("uncertain", "二次识别未确认相同差异，请人工复听"))
        return _report(status, "listen", findings, verified=False)
    return _report(status, "listen", findings)
