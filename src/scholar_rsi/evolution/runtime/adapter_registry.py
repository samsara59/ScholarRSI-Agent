"""In-memory adapter registry; business services remain the source of execution."""
from __future__ import annotations

from .contracts import AdapterDescriptor, EXECUTION_MODES


class EvolutionAdapterRegistry:
    def __init__(self):
        self._adapters = {}

    def register(self, adapter, *, supported_targets=(), supported_tracks=(), capabilities=()):
        adapter_id = str(getattr(adapter, "adapter_id", "") or "").strip()
        version = str(getattr(adapter, "version", "") or "").strip()
        mode = str(getattr(adapter, "execution_mode", "") or "").upper()
        if not adapter_id or not version:
            raise ValueError("Adapter must declare non-empty adapter_id and version")
        if mode not in EXECUTION_MODES:
            raise ValueError(f"Unsupported adapter execution_mode: {mode}")
        if not callable(getattr(adapter, "supports", None)):
            raise TypeError("Adapter must implement supports(target_id, track_id)")
        if mode == "COMPOSITE" and not callable(getattr(adapter, "execute", None)):
            raise TypeError("COMPOSITE adapter must implement execute(context, emit)")
        if mode == "GRANULAR":
            required = ("observe", "diagnose", "hypothesize", "plan", "execute", "evaluate")
            missing = [name for name in required if not callable(getattr(adapter, name, None))]
            if missing:
                raise TypeError("GRANULAR adapter is missing methods: " + ", ".join(missing))
        descriptor = AdapterDescriptor(
            adapter_id=adapter_id, version=version, execution_mode=mode,
            supported_targets=tuple(str(x) for x in supported_targets),
            supported_tracks=tuple(str(x) for x in supported_tracks),
            capabilities=tuple(str(x) for x in capabilities),
        )
        key = (adapter_id, version)
        existing = self._adapters.get(key)
        if existing is not None and existing[1] != descriptor:
            raise ValueError(f"Adapter descriptor conflict: {adapter_id}@{version}")
        if existing is not None and existing[0] is not adapter:
            raise ValueError(f"Adapter implementation already registered: {adapter_id}@{version}")
        self._adapters[key] = (adapter, descriptor)
        return descriptor

    def get(self, adapter_id: str, version: str | None = None):
        if version is not None:
            item = self._adapters.get((adapter_id, version))
            return item[0] if item else None
        matches = [value[0] for (key, _), value in self._adapters.items() if key == adapter_id]
        if len(matches) > 1:
            raise ValueError(f"Adapter version must be specified: {adapter_id}")
        return matches[0] if matches else None

    def describe(self):
        return [item[1] for _, item in sorted(self._adapters.items())]
