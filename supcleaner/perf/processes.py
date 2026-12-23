"""Processus en cours : liste, fenêtres visibles, éléments à ne jamais toucher."""
from __future__ import annotations

import os
import sys
import time
from dataclasses import dataclass

import psutil

WINDIR = (os.environ.get("WINDIR") or r"C:\Windows").lower()

# Sécurité, son, pavé tactile, touches de fonction, pilotes : y toucher casse une fonction du PC.
CAUTION = ("defender", "msmpeng", "securityhealth", "avast", "avg", "norton", "kaspersky", "bitdefender",
           "eset", "malwarebytes", "mcafee", "realtek", "audio", "synaptics", "elan", "touchpad",
           "hotkey", "igfx", "intel(r) graphics", "nvidia", "amd", "radeon", "bluetooth", "wlan",
           "thunderbolt", "dolby", "waves", "nahimic", "bthserv")


@dataclass
class Proc:
    pid: int
    name: str
    exe: str
    rss: int              # mémoire vive utilisée (octets)
    cpu: float            # % d'un cœur, mesuré sur un court intervalle
    created: float        # date de création : distingue un processus d'un autre qui réutiliserait son numéro
    has_window: bool


def is_caution(*texts: str) -> bool:
    t = " ".join(texts).lower()
    return any(k in t for k in CAUTION)


def is_system(exe: str) -> bool:
    return not exe or exe.lower().startswith(WINDIR)


def ask_to_close(pids: set[int]) -> None:
    """Demande aux fenêtres de ces processus de se fermer, comme un clic sur la croix (WM_CLOSE)."""
    _visible_windows(lambda user32, hwnd, pid: pid in pids and user32.PostMessageW(hwnd, 0x10, 0, 0))


def visible_window_pids() -> set[int]:
    """Processus qui ont une fenêtre visible (donc « au premier plan » pour l'utilisateur)."""
    pids: set[int] = set()
    _visible_windows(lambda user32, hwnd, pid: pids.add(pid))
    return pids


def _visible_windows(visit) -> None:
    """Appelle visit(user32, fenêtre, numéro de processus) pour chaque fenêtre visible."""
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    proto = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd) and user32.GetWindowTextLengthW(hwnd) > 0:
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            visit(user32, hwnd, pid.value)
        return True
    user32.EnumWindows(proto(cb), 0)


def list_user_processes(measure_cpu: float = 0.5) -> list[Proc]:
    """Processus des programmes installés (hors Windows lui-même et hors SUpCleaner)."""
    me = {os.getpid(), os.getppid()}
    try:
        me.update(p.pid for p in psutil.Process().children(recursive=True))
    except psutil.Error:
        pass
    procs: list[psutil.Process] = []
    for p in psutil.process_iter(["pid", "name", "exe"]):
        try:
            exe = p.info["exe"] or ""
            if p.pid in me or is_system(exe):
                continue
            p.cpu_percent(None)   # amorce la mesure du processeur
            procs.append(p)
        except psutil.Error:
            continue
    if measure_cpu:
        time.sleep(measure_cpu)
    windows = visible_window_pids()
    out = []
    for p in procs:
        try:
            with p.oneshot():
                out.append(Proc(p.pid, p.info["name"] or "", p.info["exe"] or "", p.memory_info().rss,
                                p.cpu_percent(None), p.create_time(), p.pid in windows))
        except psutil.Error:
            continue
    return out
