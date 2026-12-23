"""Exécution des tâches longues hors du fil de l'interface."""
from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import QObject, QThread, Signal


class Worker(QObject):
    progress = Signal(str)
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, fn: Callable[..., Any], *args, **kwargs):
        super().__init__()
        self.fn, self.args, self.kwargs = fn, args, kwargs

    def run(self) -> None:
        try:
            self.finished.emit(self.fn(*self.args, **self.kwargs))
        except Exception as e:  # remonte l'erreur à l'interface et au journal
            from supcleaner.core.log import log
            log.exception(f"Échec de la tâche {getattr(self.fn, '__name__', '?')}")
            self.failed.emit(str(e))


class Relay(QObject):
    """Exécute les fonctions de retour dans le fil principal (celui de l'interface).

    Avec PySide6, une lambda ou une fonction simple branchée sur un signal émis par
    un thread de travail s'exécute DANS ce thread : toucher à l'interface depuis là
    provoque « QObject::setParent: ... different thread », voire un plantage.
    Les méthodes d'un QObject vivant dans le fil principal, elles, y sont exécutées.
    """

    def __init__(self, on_done: Callable | None, on_error: Callable | None):
        super().__init__()
        self.on_done, self.on_error = on_done, on_error

    def done(self, result) -> None:
        if self.on_done:
            self.on_done(result)

    def error(self, msg) -> None:
        if self.on_error:
            self.on_error(msg)


def run_in_thread(parent: QObject, worker: Worker) -> QThread:
    """Lance worker.run dans un QThread.

    Les références sont gardées sur `parent` et libérées seulement au lancement
    suivant, depuis le fil principal : libérer un QThread depuis son propre
    signal « finished » provoque un blocage.
    """
    keep = parent.__dict__.setdefault("_threads", [])
    keep[:] = [entry for entry in keep if not entry[0].isFinished()]
    thread = QThread()
    worker.moveToThread(thread)
    thread.started.connect(worker.run)
    worker.finished.connect(thread.quit)
    worker.failed.connect(thread.quit)
    keep.append((thread, worker, getattr(worker, "_relay", None)))
    thread.start()
    return thread


def start(parent: QObject, fn: Callable, *args, on_done: Callable | None = None,
          on_error: Callable | None = None, on_progress: Callable | None = None,
          kwargs: dict | None = None, pass_progress: bool = False) -> Worker:
    """Lance fn(*args, **kwargs) en arrière-plan ; les retours s'exécutent dans le fil principal.

    pass_progress : ajoute progress=<émetteur> aux paramètres, pour que fn puisse
    publier son avancement (affiché par on_progress), avant le démarrage du thread.
    """
    w = Worker(fn, *args, **(kwargs or {}))
    if pass_progress:
        w.kwargs["progress"] = w.progress.emit
    relay = Relay(on_done, on_error)  # créé ici, donc dans le fil principal
    w._relay = relay
    w.finished.connect(relay.done)
    w.failed.connect(relay.error)
    if on_progress is not None:
        prog = Relay(on_progress, None)
        w._prog = prog
        w.progress.connect(prog.done)
    run_in_thread(parent, w)
    return w


def running(parent: QObject) -> bool:
    return any(entry[0].isRunning() for entry in parent.__dict__.get("_threads", []))


def wait_all(parent: QObject, ms: int = 3000) -> None:
    """À la fermeture : laisse finir les tâches en cours."""
    for entry in parent.__dict__.get("_threads", []):
        entry[0].quit()
        entry[0].wait(ms)
