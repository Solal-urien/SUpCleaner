"""Faux positifs connus de vulture (code utilisé de façon invisible pour l'analyse statique).

Utilisation : python -m vulture supcleaner tests tools/vulture_whitelist.py --min-confidence 60
"""
# ruff: noqa
from supcleaner.cleaning.special_rules import _SHQUERYRBINFO
from supcleaner.core.history import History
from supcleaner.extensions import Extension
from supcleaner.gui.history_page import BarChart
from supcleaner.gui.treemap import TreemapWidget
from supcleaner.core.registry import VIEW32
from supcleaner.uninstaller import Program

_SHQUERYRBINFO.cbSize        # champ lu par l'API Windows SHQueryRecycleBinW
History.row_factory          # attribut de sqlite3.Connection affecté (API standard)
BarChart.paintEvent          # méthode Qt appelée par le moteur de rendu
TreemapWidget.mouseMoveEvent         # méthodes Qt appelées par les événements de souris
TreemapWidget.mousePressEvent
TreemapWidget.mouseDoubleClickEvent
Extension.permissions        # donnée conservée pour un affichage détaillé futur
Program.quiet_uninstall      # prévu pour la désinstallation silencieuse (phase Mises à jour)
VIEW32                       # constante publique (vue 32 bits du registre)
isolated_env                 # fixture pytest « autouse », appelée par pytest
_prog                        # référence gardée exprès : évite la destruction du relais Qt
no_real_process  # tests/conftest.py : fixture pytest « autouse », appelée par pytest avant chaque test
isolated_pc      # idem
