import sys

from .base import AdapterError, AppEntry, SystemAdapter


def get_adapter() -> SystemAdapter:
    if sys.platform.startswith("linux"):
        from .linux import LinuxAdapter

        return LinuxAdapter()
    if sys.platform == "win32":
        from .windows import WindowsAdapter

        return WindowsAdapter()
    raise NotImplementedError("James suporta Linux e Windows. Para outro sistema, implemente james.system.base.SystemAdapter.")


__all__ = ["get_adapter", "SystemAdapter", "AppEntry", "AdapterError"]
