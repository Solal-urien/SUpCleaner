"""Point d'entrée : python -m supcleaner  (ajoute --admin pour demander l'élévation)."""
import logging
import os
import sys

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from supcleaner import APP_NAME
from supcleaner.core.admin import is_admin, relaunch_as_admin, wants_admin
from supcleaner.core import log as logmod
from supcleaner.core import signature, updater
from supcleaner.core.config import Settings
from supcleaner.core.shortcut import APP_ID, ICON
from supcleaner.gui.main_window import MainWindow
from supcleaner.gui import french, theme


def _fix_shortcuts_later() -> None:
    """En arrière-plan : met la même identité dans les raccourcis existants (icône unique)."""
    import threading
    from supcleaner.core import shortcut

    def run() -> None:
        try:
            shortcut.fix_existing()
        except Exception as e:      # sans conséquence : seulement l'icône en double
            logmod.log.warning("Identité des raccourcis non mise à jour : %s", e)
    threading.Thread(target=run, daemon=True).start()


def _clean_update_later() -> None:
    import threading
    threading.Thread(target=updater.clean_up, daemon=True).start()


def self_test() -> int:
    """« --self-test » : vérifie que tout ce dont l'application a besoin est bien livré avec elle.

    Lancé par tools/build_exe.py sur l'exécutable fini, sans afficher de fenêtre : un fichier oublié
    (règles, icône, coche SVG) ne se verrait sinon que chez l'utilisateur. Code 0 si tout va bien.
    """
    from pathlib import Path
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    app = QApplication(sys.argv[:1])
    theme.apply(app, "dark")
    import yaml
    from supcleaner.cleaning.file_rules import RULES_DIR
    rules = [yaml.safe_load(p.read_text(encoding="utf-8")) for p in RULES_DIR.glob("*.yaml")]
    checks = {
        "boutons en français": french.install(app),
        "règles de nettoyage": len(rules) >= 2 and all(rules),
        "vérification des signatures": signature.works(),
        "icône": not QIcon(str(ICON)).pixmap(32, 32).isNull(),
        "coche SVG": not QIcon(str(Path(theme.__file__).with_name("check.svg"))).pixmap(16, 16).isNull(),
        "fenêtre": MainWindow(False).stack.count() > 10,
    }
    failed = [name for name, ok in checks.items() if not ok]
    logmod.log.info("Autotest : %s", "échec de " + ", ".join(failed) if failed else "tout est présent")
    return 1 if failed else 0


def main() -> int:
    logmod.setup()
    if "--self-test" in sys.argv:
        try:
            return self_test()
        except Exception:       # sans ceci, l'exe afficherait une fenêtre d'erreur et attendrait un clic
            logmod.log.exception("Autotest interrompu")
            return 1
    if updater.INSTALL in sys.argv:
        return updater.install(sys.argv)
    if getattr(sys, "frozen", False):
        # Windows verrouille le dossier de travail d'un programme, et les outils lancés en héritent :
        # rester dans celui de l'application empêcherait de la mettre à jour
        os.chdir(os.path.expanduser("~"))
    logmod.install_qt_handler()
    logmod.log.info(f"{logmod.start_message()} administrateur : {is_admin()}")
    if wants_admin(sys.argv) and not is_admin():
        if relaunch_as_admin():
            return 0            # demande refusée : on continue en mode limité
    if sys.platform == "win32":  # icône propre dans la barre des tâches
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        _fix_shortcuts_later()
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setWindowIcon(QIcon(str(ICON)))
    if not french.install(app):
        logmod.log.warning("Traduction française de Qt introuvable")
    theme.apply(app, Settings.load().theme)
    w = MainWindow(is_admin())
    w.reveal()
    _clean_update_later()
    if not w.start():
        return 0
    code = app.exec()
    if w.still_running():
        # Python attendrait la fin des outils Windows interrogés (plusieurs minutes parfois) : fenêtre
        # fermée mais processus encore là, exe verrouillé. closeEvent a déjà demandé l'arrêt et patienté.
        logmod.log.info("Fermeture : tâche de fond abandonnée")
        logging.shutdown()
        os._exit(code)
    return code


if __name__ == "__main__":
    sys.exit(main())
