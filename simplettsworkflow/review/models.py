from dataclasses import dataclass


@dataclass(frozen=True)
class Finding:
    code: str
    message: str


@dataclass
class Comparison:
    category: str
    score: int | None
    findings: list[Finding]
    critical: bool = False
    tail_missing: bool = False
    positions: tuple[int, ...] = ()
    # Normalized differences, independent of UI messages and ASR timestamps.
    differences: tuple = ()

    @property
    def issues(self):
        return [finding.message for finding in self.findings]
