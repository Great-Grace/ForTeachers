"""One provider per route: the profile's own provider for most stages, another for the stages an experiment moves.

The pipeline holds one provider; this one passes each call to the provider its route names (`RouteSpec.provider`).
"""

from __future__ import annotations

from contracts import CallSpec, ProviderResult
from providers import ProviderError


class RoutedProvider:
    is_live = True
    is_dev = False

    def __init__(self, providers: dict[str, object]):
        if not providers or any(getattr(p, "is_live", False) is not True for p in providers.values()):
            raise ValueError("every routed provider must be live")
        self.providers = providers
        self.PROVENANCE = "+".join(getattr(p, "PROVENANCE", type(p).__name__) for p in providers.values())
        self.model = "+".join(str(getattr(p, "model", "")) for p in providers.values())

    def _for(self, spec: CallSpec):
        provider = self.providers.get(spec.route.provider)
        if provider is None:
            raise ProviderError("unsupported", f"No provider for route {spec.route.provider!r}")
        return provider

    def count_input_tokens(self, spec: CallSpec) -> int:
        return self._for(spec).count_input_tokens(spec)

    def invoke(self, spec: CallSpec) -> ProviderResult:
        return self._for(spec).invoke(spec)
