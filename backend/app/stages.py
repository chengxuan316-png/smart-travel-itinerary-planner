"""Which evidence checks run for a request.

Two stages, each on by default and each switchable, so their effect can be measured:

- coverage: the knowledge service drops passages that are related but cannot answer
  (unknown place, missing kind of fact, route without both ends). knowledge/coverage.py.
- fact_check: after the reply is written, every typed claim in it (times, prices,
  durations, booking rules, direct routes, dynamic facts) must be found in, or derived
  from, what the tools returned this turn. app/agent/factcheck.py.

The ablation (evaluation/ablation) runs the same questions as

    A  current RAG           coverage off, fact check off
    B  + coverage            coverage on,  fact check off
    C  + fact check          coverage off, fact check on
    D  both stages           coverage on,  fact check on

by sending X-Eval-Config: A|B|C|D. The header is ignored unless the server was started
with TRAVEL_EVAL_OVERRIDES=true, so a public deployment cannot be switched to a weaker
configuration by a client.
"""
from contextvars import ContextVar
from dataclasses import dataclass
import os


@dataclass(frozen=True)
class Stages:
    coverage: bool
    fact_check: bool
    name: str = ""


CONFIGS = {
    "A": Stages(False, False, "A"),
    "B": Stages(True, False, "B"),
    "C": Stages(False, True, "C"),
    "D": Stages(True, True, "D"),
}


def _flag(name, default):
    return os.environ.get(name, default).strip().lower() in ("1", "true", "yes", "on")


def default():
    coverage = _flag("TRAVEL_EVIDENCE_COVERAGE", "true")
    fact_check = _flag("TRAVEL_FACT_CHECK", "true")
    name = next((k for k, v in CONFIGS.items() if (v.coverage, v.fact_check) == (coverage, fact_check)), "")
    return Stages(coverage, fact_check, name)


def overrides_allowed():
    return _flag("TRAVEL_EVAL_OVERRIDES", "false")


_current: ContextVar = ContextVar("stages", default=None)


def current() -> Stages:
    return _current.get() or default()


def use(header):
    """Set this request's stages from X-Eval-Config, when overrides are allowed.
    Returns a token for `reset`. An unknown value is an error, not a silent default:
    an ablation run must never measure a configuration it did not ask for."""
    if header and overrides_allowed():
        key = header.strip().upper()
        if key not in CONFIGS:
            raise ValueError(f"X-Eval-Config must be one of {', '.join(CONFIGS)}")
        return _current.set(CONFIGS[key])
    return _current.set(default())


def reset(token):
    _current.reset(token)
