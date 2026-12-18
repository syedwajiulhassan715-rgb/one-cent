"""Driver registry. Drivers are imported lazily so a missing one only fails when it is asked for."""
from __future__ import annotations

import importlib

# kind -> (module, class, short prefix for the default agent id)
DRIVERS = {
    "claude-code": ("bridge.drivers.claude_code", "ClaudeCodeDriver", "claude"),
    "grok-build": ("bridge.drivers.grok_build", "GrokBuildDriver", "grok"),
    "codex": ("bridge.drivers.codex", "CodexDriver", "codex"),
    "fake": ("bridge.drivers.fake", "FakeDriver", "fake"),
}


class DriverNotFound(Exception):
    pass


def kinds() -> list[str]:
    return list(DRIVERS)


def short_name(kind: str) -> str:
    if kind not in DRIVERS:
        raise DriverNotFound(f"unknown agent kind {kind!r}; choose one of: {', '.join(DRIVERS)}")
    return DRIVERS[kind][2]


def get_driver(kind: str, **kwargs):
    if kind not in DRIVERS:
        raise DriverNotFound(f"unknown agent kind {kind!r}; choose one of: {', '.join(DRIVERS)}")
    module_name, class_name, _ = DRIVERS[kind]
    try:
        module = importlib.import_module(module_name)
    except ModuleNotFoundError as exc:
        if exc.name == module_name:
            raise DriverNotFound(
                f"the {kind} driver ({module_name.replace('.', '/')}.py) is not present in this checkout") from None
        raise DriverNotFound(f"the {kind} driver could not be loaded: {exc}") from None
    cls = getattr(module, class_name, None)
    if cls is None:
        raise DriverNotFound(f"{module_name} has no {class_name}")
    return cls(**kwargs)
