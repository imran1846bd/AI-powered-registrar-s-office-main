"""Request-scoped model selection; agent delegation still uses native model tools."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
import re
import threading
import time
from typing import Callable

from registrar_agent.shared.errors import ModelUnavailable

# Only clearly simple, read-only requests use the smaller model. Everything
# ambiguous, multi-part, sensitive, or involving changes uses advanced.
_SIMPLE = re.compile(r"^(?:hi|hello|hey|thanks|thank you|what can you do|(?:show|what(?:'s| is)|view|get) (?:my )?(?:gpa|grades|schedule|profile|holds|courses|advisees))(?:[.!?\s]*)$", re.I)

_WRITE = re.compile(r"\b(?:enroll|register|drop|withdraw|delete|cancel|change|add|send|order|update)\b", re.I)
_MULTI = re.compile(r"\b(?:and then|then|also)\b", re.I)

_MATH = re.compile(r"\b(?:calculate|calculation|compute|solve|equation|percentage|percent|arithmetic|weighted average|how many credits|how much.*(?:gpa|grade))\b|\d+\s*[-+*/]\s*\d+", re.I)

@dataclass
class RouteDecision:
    tier: str
    model: str
    reason: str
    on_fallback: Callable | None = None
    can_fallback: Callable | None = None
    offline: bool = False  # switched to the offline model during this request

class ModelRouter:
    def __init__(self, basic, advanced, math, basic_name, advanced_name, math_name,
                 offline=None, offline_name=None):
        self.basic, self.advanced, self.math = basic, advanced, math
        self.basic_name, self.advanced_name, self.math_name = basic_name, advanced_name, math_name
        # Used only when the hosted models are unreachable (an outage), never
        # as a quality fallback: a small local model answers worse.
        self.offline, self.offline_name = offline, offline_name
        # After the hosted models fail, skip them for this long instead of
        # waiting for the same error on every call.
        self.outage_seconds = 60.0
        self._hosted_down_until = 0.0
        self._outage_lock = threading.Lock()
        self._route = ContextVar('uniregai_model_route', default=None)

    def choose(self, message):
        if _WRITE.search(message) or _MULTI.search(message) or len(message) > 400:
            return RouteDecision('advanced', self.advanced_name, 'multi-step or changing request')
        if _MATH.search(message):
            return RouteDecision('math', self.math_name, 'calculation or numerical reasoning request')
        simple = bool(_SIMPLE.fullmatch(' '.join(message.split())))
        return RouteDecision('basic' if simple else 'advanced',
                             self.basic_name if simple else self.advanced_name,
                             'simple read-only request' if simple else 'complex or uncertain request')

    @contextmanager
    def request(self, message):
        decision = self.choose(message)
        token = self._route.set(decision)
        try:
            yield decision
        finally:
            self._route.reset(token)

    def current_is_local(self) -> bool:
        """True when this request is answered by a local Ollama model."""
        from registrar_agent.llm import OllamaModel

        decision = self._route.get()
        if decision is not None and decision.offline:
            return True
        model = self._tier_model(decision.tier) if decision else self.basic
        return isinstance(model, OllamaModel)

    def check(self):
        self.basic.check()  # Advanced availability is handled when selected.

    def retry_with_basic(self, reason):
        """Retry before delegation or tool execution only; never replay actions."""
        decision = self._route.get()
        if (decision is None or decision.tier == 'basic' or
                (decision.can_fallback is not None and not decision.can_fallback())):
            return False
        # Re-running the same model with the same settings repeats the same
        # (deterministic, temperature 0) failure and only doubles the wait.
        if self._same_model(self._tier_model(decision.tier), self.basic):
            return False
        decision.tier = 'basic'
        decision.model = self.basic_name
        if decision.on_fallback:
            decision.on_fallback(reason)
        return True

    def _tier_model(self, tier):
        return {'advanced': self.advanced, 'math': self.math}.get(tier, self.basic)

    @staticmethod
    def _same_model(a, b):
        """True when two clients would send identical requests (same model and thinking setting)."""
        if a is b:
            return True
        name_a, name_b = getattr(a, 'model', None), getattr(b, 'model', None)
        return (isinstance(name_a, str) and name_a == name_b and
                type(a) is type(b) and
                getattr(a, 'base_url', None) == getattr(b, 'base_url', None) and
                getattr(a, 'reasoning_effort', None) == getattr(b, 'reasoning_effort', None))

    def chat(self, messages, tools=None):
        decision = self._route.get()
        model = self._tier_model(decision.tier) if decision else self.basic
        if self.offline is not None and time.monotonic() < self._hosted_down_until:
            return self._offline_chat(messages, tools, decision,
                                      ModelUnavailable("hosted models are down"))
        try:
            return model.chat(messages, tools)
        except ModelUnavailable as error:
            if model is not self.basic and self.retry_with_basic('selected model unavailable'):
                try:
                    return self.basic.chat(messages, tools)
                except ModelUnavailable as basic_error:
                    error = basic_error
            if self.offline is not None and (decision is None or decision.can_fallback is None
                                             or decision.can_fallback()):
                with self._outage_lock:
                    self._hosted_down_until = time.monotonic() + self.outage_seconds
            return self._offline_chat(messages, tools, decision, error)

    def _offline_chat(self, messages, tools, decision, error):
        """Last resort during an outage. Not after a completed write, so a
        different model never continues a request that already changed records."""
        if self.offline is None or (decision is not None and decision.can_fallback is not None
                                    and not decision.can_fallback()):
            raise error
        if decision is not None and decision.on_fallback and not decision.offline:
            decision.offline = True  # report the switch once per request
            decision.model = self.offline_name
            decision.on_fallback(f"hosted model unavailable; using offline model {self.offline_name}")
        return self.offline.chat(messages, tools)
