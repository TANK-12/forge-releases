"""sync_uninstall_version from Forge's forge_portable.py, copied as committed, for
the winget check (Relay task 1831): the release under test predates it."""

from __future__ import annotations

import importlib
import os
import re
import sys
from typing import Any

APP_ID = "local.forge.Forge"
UNINSTALL_KEY = rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{APP_ID}_is1"


def sync_uninstall_version(root: str, version: str, reg: Any = None) -> bool:
    """Write this copy's version into its Windows uninstall entry when Forge
    updated itself since setup wrote it; True when the entry changed.

    winget (release/packages.py) reads DisplayVersion to tell what is
    installed. Without this, a Forge that updated itself still looks like
    the version setup put in, and `winget upgrade` would offer the update
    it already has. Only the entry whose InstallLocation is this copy's
    folder changes, so a copy unzipped elsewhere never claims the installed
    one's entry. False on other systems and for a version from source.
    """
    if not re.fullmatch(r"\d+(\.\d+)+", version):
        return False
    if reg is None:
        try:
            reg = importlib.import_module("winreg")  # Windows only
        except ImportError:
            return False
    access = reg.KEY_QUERY_VALUE | reg.KEY_SET_VALUE
    try:
        with reg.OpenKey(reg.HKEY_CURRENT_USER, UNINSTALL_KEY, 0, access) as key:
            # Inno Setup writes the folder with a trailing backslash
            place = str(reg.QueryValueEx(key, "InstallLocation")[0]).strip().rstrip("\\/")
            clean_root = root.strip().rstrip("\\/")
            if not place or not clean_root:
                return False
            if os.path.normcase(os.path.normpath(place)) != os.path.normcase(
                os.path.normpath(clean_root)
            ):
                return False
            try:
                written = reg.QueryValueEx(key, "DisplayVersion")[0]
            except OSError:
                written = None
            if written == version:
                return False
            reg.SetValueEx(key, "DisplayVersion", 0, reg.REG_SZ, version)
            return True
    except OSError:  # no entry (an unzipped copy) or no right to change it
        return False


print(sync_uninstall_version(sys.argv[1], sys.argv[2]))
