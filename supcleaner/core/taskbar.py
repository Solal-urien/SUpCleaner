"""Demande à Windows d'épingler SUpCleaner à la barre des tâches (API officielle TaskbarManager).

Windows affiche sa propre question : l'utilisateur décide. L'API fait partie de WinRT, les fonctions
modernes de Windows, sans équivalent dans Python : on l'appelle avec ctypes, qui sait utiliser les objets
COM (des tables de fonctions en mémoire). Numéros de fonctions et identifiants : en-têtes de Microsoft.
À appeler depuis la fenêtre active (fil principal), avec un raccourci SUpCleaner dans le menu Démarrer.
"""
from __future__ import annotations

import ctypes
import sys
import uuid
from typing import Any

from supcleaner.core import registry

CLASS = "Windows.UI.Shell.TaskbarManager"
IID_STATICS = "db32ab74-de52-4fe6-b7b6-95ff9f8395df"
IID_DESKTOP = "cdfefd63-e879-4134-b9a7-8283f05f9480"       # présent si les applications classiques y ont droit
IID_ASYNC_INFO = "00000036-0000-0000-c000-000000000046"

# Rang de chaque fonction dans sa table (0 à 5 : fonctions communes à tous les objets WinRT)
QUERY, RELEASE = 0, 2
GET_DEFAULT = 6
PINNING_ALLOWED, REQUEST_PIN = 7, 10
ASYNC_STATUS, ASYNC_ERROR = 7, 8
ASYNC_RESULT = 8
STARTED, COMPLETED, CANCELED = 0, 1, 2

# Avant janvier 2026, Windows réservait l'épinglage aux éditeurs autorisés par Microsoft
LIMITED = (r"SOFTWARE\Microsoft\Windows\CurrentVersion\AppModel\LimitedAccessFeatures"
           r"\com.microsoft.windows.taskbar.pin")
LIMITED_NAME = "4096B239A7295B635C090E647E867B5707DA6AB6CB78340B01FE4E0C8F4953D4"


class Unavailable(Exception):
    """Windows ne permet pas l'épinglage par une application sur ce PC."""


def _check(hr: int, what: str) -> None:
    if hr < 0:
        raise OSError(f"{what} : code 0x{hr & 0xFFFFFFFF:08X}")


def _call(obj: Any, rank: int, *args: Any) -> int:
    """Appelle la fonction n° rank de l'objet COM obj."""
    prototype = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)
    table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    types = [ctypes.c_void_p] * (len(args) + 1)
    return prototype(ctypes.c_long, *types)(table[rank])(obj, *args)


def _guid(text: str) -> Any:
    return ctypes.create_string_buffer(uuid.UUID(text).bytes_le, 16)


def _query(obj: Any, iid: str) -> ctypes.c_void_p:
    out = ctypes.c_void_p()
    _check(_call(obj, QUERY, _guid(iid), ctypes.byref(out)), "interface absente")
    return out


def _release(obj: Any) -> None:
    if obj:
        _call(obj, RELEASE)


def _factory() -> ctypes.c_void_p:
    if sys.platform != "win32":
        raise Unavailable("réservé à Windows")
    combase = ctypes.WinDLL("combase")
    text, out = ctypes.c_void_p(), ctypes.c_void_p()
    _check(combase.WindowsCreateString(ctypes.c_wchar_p(CLASS), len(CLASS), ctypes.byref(text)), "texte")
    try:
        _check(combase.RoGetActivationFactory(text, _guid(IID_STATICS), ctypes.byref(out)), "barre des tâches")
    finally:
        combase.WindowsDeleteString(text)
    return out


class PinRequest:
    """Une demande en cours : interroger poll() jusqu'à obtenir une réponse."""

    def __init__(self) -> None:
        if registry.REG.values("HKLM", LIMITED).get(LIMITED_NAME):
            raise Unavailable("cette version de Windows réserve l'épinglage aux éditeurs autorisés")
        self._operation = ctypes.c_void_p()
        self._info = ctypes.c_void_p()
        factory, manager = _factory(), ctypes.c_void_p()
        try:
            _release(_query(factory, IID_DESKTOP))
            _check(_call(factory, GET_DEFAULT, ctypes.byref(manager)), "barre des tâches")
            allowed = ctypes.c_ubyte()
            _check(_call(manager, PINNING_ALLOWED, ctypes.byref(allowed)), "autorisation")
            if not allowed.value:
                raise Unavailable("l'épinglage est désactivé sur ce PC")
            _check(_call(manager, REQUEST_PIN, ctypes.byref(self._operation)), "demande refusée")
            self._info = _query(self._operation, IID_ASYNC_INFO)
        except BaseException:
            self.close()
            raise
        finally:
            _release(manager)
            _release(factory)

    def poll(self) -> bool | None:
        """None : en attente de la réponse ; True : épinglé ; False : refusé par l'utilisateur."""
        status = ctypes.c_int()
        _check(_call(self._info, ASYNC_STATUS, ctypes.byref(status)), "état")
        if status.value == STARTED:
            return None
        if status.value == CANCELED:
            return False
        if status.value != COMPLETED:
            error = ctypes.c_long()
            _check(_call(self._info, ASYNC_ERROR, ctypes.byref(error)), "état")
            raise OSError(f"épinglage impossible : code 0x{error.value & 0xFFFFFFFF:08X}")
        pinned = ctypes.c_ubyte()
        _check(_call(self._operation, ASYNC_RESULT, ctypes.byref(pinned)), "résultat")
        return bool(pinned.value)

    def close(self) -> None:
        info, self._info = self._info, ctypes.c_void_p()
        operation, self._operation = self._operation, ctypes.c_void_p()
        _release(info)
        _release(operation)
