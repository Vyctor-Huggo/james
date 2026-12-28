import sys

from .base import AdapterError, AppEntry, SystemAdapter


def get_adapter() -> SystemAdapter:
    if sys.platform.startswith("linux"):
        from .linux import LinuxAdapter

        return LinuxAdapter()
    raise NotImplementedError("James suporta Linux. Para outro sistema, implemente james.system.base.SystemAdapter.")


__all__ = ["get_adapter", "SystemAdapter", "AppEntry", "AdapterError"]
