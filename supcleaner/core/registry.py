"""Accès au registre Windows derrière une petite interface.

Les modules n'appellent que `REG.values()`, `REG.subkeys()`, etc. Les tests
remplacent `REG` par un `FakeRegistry` en mémoire.
"""
from __future__ import annotations

# Sécurité (B404) : reg.exe appelé par chemin complet
import subprocess  # nosec B404
import sys
from typing import Any

from supcleaner.core import sysbin

VIEW64, VIEW32 = 64, 32


class Registry:
    def _open(self, hive: str, path: str, view: int, write: bool = False):
        import winreg
        h = {"HKCU": winreg.HKEY_CURRENT_USER, "HKLM": winreg.HKEY_LOCAL_MACHINE}[hive]
        access = (winreg.KEY_ALL_ACCESS if write else winreg.KEY_READ)
        access |= winreg.KEY_WOW64_64KEY if view == VIEW64 else winreg.KEY_WOW64_32KEY
        return winreg.OpenKey(h, path, 0, access)

    def exists(self, hive: str, path: str, view: int = VIEW64) -> bool:
        try:
            self._open(hive, path, view).Close()
            return True
        except OSError:
            return False

    def values(self, hive: str, path: str, view: int = VIEW64) -> dict[str, Any]:
        import winreg
        out = {}
        try:
            with self._open(hive, path, view) as k:
                i = 0
                while True:
                    try:
                        name, data, _ = winreg.EnumValue(k, i)
                    except OSError:
                        break
                    out[name] = data
                    i += 1
        except OSError:
            pass
        return out

    def subkeys(self, hive: str, path: str, view: int = VIEW64) -> list[str]:
        import winreg
        out = []
        try:
            with self._open(hive, path, view) as k:
                i = 0
                while True:
                    try:
                        out.append(winreg.EnumKey(k, i))
                    except OSError:
                        break
                    i += 1
        except OSError:
            pass
        return out

    def set_binary(self, hive: str, path: str, name: str, data: bytes, view: int = VIEW64) -> None:
        import winreg
        with winreg.CreateKeyEx({"HKCU": winreg.HKEY_CURRENT_USER, "HKLM": winreg.HKEY_LOCAL_MACHINE}[hive],
                                path, 0, winreg.KEY_SET_VALUE |
                                (winreg.KEY_WOW64_64KEY if view == VIEW64 else winreg.KEY_WOW64_32KEY)) as k:
            winreg.SetValueEx(k, name, 0, winreg.REG_BINARY, data)

    def set_string(self, hive: str, path: str, name: str, data: str, view: int = VIEW64,
                   expand: bool = False) -> None:
        """expand : type REG_EXPAND_SZ, dont Windows remplace les variables (%ProgramFiles%)."""
        import winreg
        with winreg.CreateKeyEx({"HKCU": winreg.HKEY_CURRENT_USER, "HKLM": winreg.HKEY_LOCAL_MACHINE}[hive],
                                path, 0, winreg.KEY_SET_VALUE |
                                (winreg.KEY_WOW64_64KEY if view == VIEW64 else winreg.KEY_WOW64_32KEY)) as k:
            winreg.SetValueEx(k, name, 0, winreg.REG_EXPAND_SZ if expand else winreg.REG_SZ, data)

    def set_dword(self, hive: str, path: str, name: str, data: int, view: int = VIEW64) -> None:
        """Nombre entier sur 32 bits, le type de la plupart des options de Windows."""
        import winreg
        with winreg.CreateKeyEx({"HKCU": winreg.HKEY_CURRENT_USER, "HKLM": winreg.HKEY_LOCAL_MACHINE}[hive],
                                path, 0, winreg.KEY_SET_VALUE |
                                (winreg.KEY_WOW64_64KEY if view == VIEW64 else winreg.KEY_WOW64_32KEY)) as k:
            winreg.SetValueEx(k, name, 0, winreg.REG_DWORD, data)

    def delete_value(self, hive: str, path: str, name: str, view: int = VIEW64) -> None:
        import winreg
        with self._open(hive, path, view, write=True) as k:
            winreg.DeleteValue(k, name)

    def export_key(self, hive: str, path: str, dest: str, view: int = VIEW64) -> bool:
        """Sauvegarde .reg (outil reg.exe de Windows). Renvoie False si la clé n'existe pas."""
        args = [sysbin.REG, "export", f"{hive}\\{path}", dest, "/y", "/reg:64" if view == VIEW64 else "/reg:32"]
        # Sécurité (B603) : reg.exe de System32, arguments en liste (pas de shell)
        r = subprocess.run(args, capture_output=True,  # nosec B603
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return r.returncode == 0

    def delete_tree(self, hive: str, path: str, view: int = VIEW64) -> None:
        args = [sysbin.REG, "delete", f"{hive}\\{path}", "/f", "/reg:64" if view == VIEW64 else "/reg:32"]
        # Sécurité (B603) : reg.exe de System32, arguments en liste (pas de shell)
        r = subprocess.run(args, capture_output=True,  # nosec B603
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if r.returncode != 0:
            raise OSError(r.stderr.decode(errors="replace").strip() or "reg delete a échoué")


class FakeRegistry(Registry):
    """Registre en mémoire pour les tests : {(hive, view): {chemin: {valeur: donnée}}}."""

    def __init__(self):
        self.data: dict[tuple[str, int], dict[str, dict[str, Any]]] = {}

    def _keys(self, hive, view):
        return self.data.setdefault((hive, view), {})

    def put(self, hive: str, path: str, values: dict | None = None, view: int = VIEW64) -> None:
        self._keys(hive, view).setdefault(path.lower(), {}).update(values or {})
        # crée les clés parentes
        parts = path.split("\\")
        self._names = getattr(self, "_names", {})
        for i in range(1, len(parts) + 1):
            sub = "\\".join(parts[:i])
            self._keys(hive, view).setdefault(sub.lower(), {})
            self._names.setdefault((hive, view, sub.lower()), sub)

    def exists(self, hive, path, view=VIEW64):
        return path.lower() in self._keys(hive, view)

    def values(self, hive, path, view=VIEW64):
        return dict(self._keys(hive, view).get(path.lower(), {}))

    def subkeys(self, hive, path, view=VIEW64):
        prefix = path.lower() + "\\"
        out = set()
        for k in self._keys(hive, view):
            if k.startswith(prefix):
                child = k[len(prefix):].split("\\")[0]
                real = getattr(self, "_names", {}).get((hive, view, prefix + child), prefix + child)
                out.add(real.split("\\")[-1])
        return sorted(out)

    def set_binary(self, hive, path, name, data, view=VIEW64):
        self.put(hive, path, {name: data}, view)

    def set_string(self, hive, path, name, data, view=VIEW64, expand=False):
        self.put(hive, path, {name: data}, view)

    def set_dword(self, hive, path, name, data, view=VIEW64):
        self.put(hive, path, {name: data}, view)

    def delete_value(self, hive, path, name, view=VIEW64):
        del self._keys(hive, view)[path.lower()][name]

    def export_key(self, hive, path, dest, view=VIEW64):
        if not self.exists(hive, path, view):
            return False
        with open(dest, "w", encoding="utf-8") as f:
            f.write(repr(self.values(hive, path, view)))
        return True

    def delete_tree(self, hive, path, view=VIEW64):
        keys = self._keys(hive, view)
        for k in [k for k in keys if k == path.lower() or k.startswith(path.lower() + "\\")]:
            del keys[k]


REG: Registry = Registry() if sys.platform == "win32" else FakeRegistry()

