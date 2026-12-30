"""Page « Bilan de santé » : note globale, vérifications par catégorie, corrections et réparation de Windows."""
from __future__ import annotations

import json
import re
import threading
from datetime import datetime

from PySide6.QtCore import QUrl, Qt, Signal
from PySide6.QtGui import QDesktopServices, QFont
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPlainTextEdit, QProgressBar,
                               QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from supcleaner import health
from supcleaner.core import sysbin
from supcleaner.gui import workers
from supcleaner.gui.common import BAD, GOOD, MUTED, WARN, page_header
from supcleaner.gui.fast_start import ask_and_set
from supcleaner.health import repair

COLOR = {"ok": GOOD, "warn": WARN, "bad": BAD, "info": MUTED, "unknown": MUTED}
NOISE = re.compile(r"\d{1,3}(?:[.,]\d+)?\s*%")


def log_lines(text: str) -> list[str]:
    """Lignes utiles d'une sortie DISM/SFC : sans les barres et compteurs de progression répétés."""
    out = []
    for seg in re.split(r"[\r\n]+", text):
        s = seg.strip()
        if not s or set(s) <= set("[]=-. ") or (NOISE.search(s) and len(s) < 80):
            continue
        out.append(s)
    return out


def summarize(checks: list[health.Check]) -> str:
    n = {lvl: sum(c.level == lvl for c in checks) for lvl in health.LEVELS}
    parts = [f"{n['bad']} à corriger", f"{n['warn']} à surveiller", f"{n['ok']} bon(s)"]
    if n["unknown"]:
        parts.append(f"{n['unknown']} non vérifié(s)")
    return ", ".join(parts)


class HealthPage(QWidget):
    open_page = Signal(str)

    def __init__(self, is_admin: bool):
        super().__init__()
        self.is_admin = is_admin
        self.checks: list[health.Check] = []
        self.cancel = threading.Event()
        self.repairing = False
        lay = QVBoxLayout(self); lay.setContentsMargins(24, 20, 24, 16)
        lay.addWidget(page_header(
            "Bilan de santé",
            "Sécurité, mises à jour, intégrité de Windows, stockage, performances et matériel, jugés d'après "
            "Windows lui-même et les critères publiés par Microsoft. La colonne « Critère » indique d'où vient "
            "chaque verdict. Rien n'est modifié par le bilan."))

        top = QHBoxLayout()
        self.score = QLabel("--")
        self.score.setMinimumWidth(120); self.score.setAlignment(Qt.AlignCenter)
        self._score_style(MUTED.name())
        top.addWidget(self.score)
        col = QVBoxLayout()
        self.verdict = QLabel("Cliquez sur « Analyser » pour obtenir une note sur 100.")
        self.verdict.setStyleSheet("font-size: 17px; font-weight: 600;")   # le thème fixe la taille par feuille de style
        self.counts = QLabel(""); self.counts.setObjectName("muted"); self.counts.setWordWrap(True)
        col.addWidget(self.verdict); col.addWidget(self.counts)
        top.addLayout(col, 1)
        self.btn_run = QPushButton("Analyser"); self.btn_run.setObjectName("primary")
        self.btn_run.clicked.connect(self.run)
        self.btn_repair = QPushButton("Réparer Windows")
        self.btn_repair.setToolTip("DISM puis SFC : vérifie et répare les fichiers système de Windows")
        self.btn_repair.clicked.connect(self._repair)
        if not is_admin:
            self.btn_repair.setEnabled(False); self.btn_repair.setToolTip("Nécessite les droits administrateur")
        top.addWidget(self.btn_repair); top.addWidget(self.btn_run)
        lay.addLayout(top)

        self.status = QLabel(""); self.status.setObjectName("muted"); self.status.setWordWrap(True)
        lay.addWidget(self.status)

        self.tree = QTreeWidget(); self.tree.setColumnCount(3)
        self.tree.setHeaderLabels(["Vérification", "État", "Critère"])
        h = self.tree.header(); h.setStretchLastSection(False)
        h.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(1, QHeaderView.Stretch); h.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.tree.currentItemChanged.connect(self._explain)
        lay.addWidget(self.tree, 1)

        box = QFrame(); box.setFrameShape(QFrame.StyledPanel)
        bl = QHBoxLayout(box)
        self.detail = QLabel("Sélectionnez une ligne pour savoir ce qui est vérifié et quoi faire.")
        self.detail.setWordWrap(True); self.detail.setTextFormat(Qt.RichText)
        self.detail.setTextInteractionFlags(Qt.TextSelectableByMouse)
        bl.addWidget(self.detail, 1)
        self.btn_fix = QPushButton(); self.btn_fix.hide(); self.btn_fix.clicked.connect(self._fix)
        side = QVBoxLayout(); side.addWidget(self.btn_fix)
        self.btn_bios = QPushButton("Entrer dans le BIOS : aide"); self.btn_bios.hide()
        self.btn_bios.clicked.connect(self._firmware_help)
        side.addWidget(self.btn_bios); side.addStretch()
        bl.addLayout(side)
        lay.addWidget(box)

        # Réparation (affichée pendant et après)
        self.rep = QWidget(); rl = QVBoxLayout(self.rep); rl.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.rep_step = QLabel(""); row.addWidget(self.rep_step, 1)
        self.btn_stop = QPushButton("Arrêter après l'étape en cours")
        self.btn_stop.setToolTip("Interrompre DISM ou SFC en plein travail peut laisser Windows dans un état "
                                 "intermédiaire : l'arrêt se fait entre deux étapes.")
        self.btn_stop.clicked.connect(self._stop); row.addWidget(self.btn_stop)
        rl.addLayout(row)
        self.rep_bar = QProgressBar(); self.rep_bar.setRange(0, 100); rl.addWidget(self.rep_bar)
        self.log = QPlainTextEdit(); self.log.setReadOnly(True); self.log.setMaximumHeight(150); rl.addWidget(self.log)
        self.rep.hide(); lay.addWidget(self.rep)
        self._show_last()

    def _score_style(self, color: str) -> None:
        self.score.setStyleSheet(f"font-size: 40px; font-weight: 700; color: {color};")

    # ----------------------------------------------------------------- bilan
    def _show_last(self) -> None:
        last = health.load_last()
        if last and last.get("score") is not None:
            try:
                when = datetime.fromisoformat(last["date"]).strftime("%d/%m/%Y à %H:%M")
            except (KeyError, ValueError):
                when = "?"
            self.counts.setText(f"Dernier bilan : {last['score']}/100, le {when}"
                                + (" (partiel, sans droits administrateur)." if last.get("admin") is False else "."))

    def run(self) -> None:
        self.btn_run.setEnabled(False)
        self.status.setText("Bilan en cours (30 s à 2 min : plusieurs outils de Windows sont interrogés)…")
        workers.start(self, health.collect, self.is_admin, pass_progress=True,
                      on_progress=lambda t: self.status.setText(f"Lu : {t}"),
                      on_done=self._done, on_error=self._error)

    def _error(self, msg: str) -> None:
        self.btn_run.setEnabled(True)
        self.status.setText(f"Erreur : {msg}")

    def _done(self, checks: list[health.Check]) -> None:
        self.btn_run.setEnabled(True)
        self.checks = checks
        s = health.score(checks)
        self.score.setText("--" if s is None else str(s))
        color = MUTED if s is None else GOOD if s >= 90 else WARN if s >= 70 else BAD
        self._score_style(color.name())
        self.verdict.setText(health.verdict(s, checks))
        self.counts.setText(summarize(checks) + " ; les informations (ℹ) ne comptent pas dans la note."
                            + (f"\n{why}" if (why := health.cap_reason(checks)) else ""))
        self.status.setText(f"Bilan du {datetime.now():%d/%m/%Y à %H:%M}."
                            + ("" if self.is_admin else " Bilan partiel : relancez en administrateur (bouton en bas "
                               "de la fenêtre) pour lire les points « non lus »."))
        self._fill(checks)
        try:
            health.save_last(checks, is_admin=self.is_admin)
        except OSError:
            pass

    def _fill(self, checks: list[health.Check]) -> None:
        self.tree.clear()
        bold = QFont(); bold.setBold(True)
        first_problem: dict[str, QTreeWidgetItem] = {}
        for cat in health.CATEGORIES:
            rows = [c for c in checks if c.category == cat]
            if not rows:
                continue
            bad, warn = sum(c.level == "bad" for c in rows), sum(c.level == "warn" for c in rows)
            state = ", ".join(p for p in (f"{bad} à corriger" if bad else "", f"{warn} à surveiller" if warn else "")
                              if p) or "Bon"
            top = QTreeWidgetItem([cat, state, ""])
            top.setFont(0, bold)
            top.setForeground(1, BAD if bad else WARN if warn else GOOD)
            self.tree.addTopLevelItem(top)
            for c in rows:
                it = QTreeWidgetItem([f"{health.ICON[c.level]}  {c.name}", c.value, c.basis])
                it.setForeground(1, COLOR[c.level])
                it.setToolTip(1, c.value)
                it.setData(0, Qt.UserRole, c)
                top.addChild(it)
                if c.level in ("bad", "warn"):
                    first_problem.setdefault(c.level, it)
            top.setExpanded(True)
        target = first_problem.get("bad") or first_problem.get("warn")   # le plus grave d'abord
        if target is not None:
            self.tree.setCurrentItem(target)

    def _explain(self, item: QTreeWidgetItem | None, _prev=None) -> None:
        c = item.data(0, Qt.UserRole) if item is not None else None
        if not isinstance(c, health.Check):
            self.detail.setText("Sélectionnez une ligne pour savoir ce qui est vérifié et quoi faire.")
            self.btn_fix.hide(); self.btn_bios.hide()
            return
        self.btn_bios.setVisible(c.fix == "firmware")
        parts = [f"<b>{c.name}</b> : {health.LABEL[c.level].lower()}"]
        if c.about:
            parts.append(c.about)
        if c.advice:
            parts.append(f"<b>Conseil :</b> {c.advice}")
        if c.basis:
            parts.append(f"<i>Critère : {c.basis}.</i>")
        self.detail.setText("<br>".join(parts))
        fix = health.FIXES.get(c.fix)
        self.btn_fix.setVisible(fix is not None)
        if fix is not None:
            self.btn_fix.setText(fix[0])
            self.btn_fix.setProperty("target", fix[1])
            needs_admin = fix[1] in ("repair", "recovery_key", "fast_on", "fast_off", "firmware")
            self.btn_fix.setEnabled(self.is_admin or not needs_admin)
            self.btn_fix.setToolTip("Nécessite les droits administrateur" if needs_admin and not self.is_admin else "")

    def _fix(self) -> None:
        target = str(self.btn_fix.property("target") or "")
        if target.startswith("page:"):
            self.open_page.emit(target[5:])
        elif target.startswith("uri:"):
            QDesktopServices.openUrl(QUrl(target[4:]))
        elif target == "uac":
            sysbin.launch([sysbin.UAC_SETTINGS])
        elif target == "repair":
            self._repair()
        elif target == "recovery_key":
            self._show_key()
        elif target in ("fast_on", "fast_off"):
            self._set_fast(target == "fast_on")
        elif target == "cleartype":
            sysbin.launch([sysbin.CTTUNE])
        elif target == "firmware":
            self._open_firmware()

    # ----------------------------------------------------------------- BIOS/UEFI
    def _firmware_setting(self) -> str:
        """Ce qu'il faut chercher dans le BIOS pour la vérification sélectionnée."""
        it = self.tree.currentItem()
        c = it.data(0, Qt.UserRole) if it is not None else None
        return repair.FIRMWARE_SETTING.get(getattr(c, "name", ""), "")

    def _firmware_help(self) -> None:
        text = repair.FIRMWARE_HELP.replace("\n\n", "<br><br>")
        if setting := self._firmware_setting():
            text += f"<br><br><b>Le réglage à changer</b><br>{setting}"
        box = QMessageBox(QMessageBox.Information, "Entrer dans le BIOS", text, parent=self)
        box.setTextFormat(Qt.RichText)
        box.setStyleSheet("QLabel#qt_msgbox_label { min-width: 680px; }")     # sinon trop haute pour un portable
        box.setTextInteractionFlags(Qt.TextSelectableByMouse)      # à copier ou à photographier avant de redémarrer
        box.exec()

    def _open_firmware(self) -> None:
        if QMessageBox.question(
                self, "Redémarrer dans le BIOS",
                "Le PC va redémarrer tout de suite et ouvrir le BIOS/UEFI. Enregistrez votre travail.\n\n"
                "• Si le disque est chiffré (BitLocker), Windows peut demander sa clé de récupération ensuite : "
                "notez-la avant, hors de ce PC.\n"
                f"• {self._firmware_setting()}\n"
                "• Ne changez rien d'autre, puis enregistrez et quittez (F10 sur la plupart des PC).\n"
                "• Photographiez cette fenêtre : elle ne sera plus visible.\n\n"
                "Redémarrer maintenant ?") != QMessageBox.Yes:
            return
        workers.start(self, repair.restart_to_firmware,
                      on_error=lambda m: QMessageBox.warning(self, "Redémarrer dans le BIOS", m))

    # ----------------------------------------------------------------- démarrage rapide
    def _set_fast(self, on: bool) -> None:
        state = ask_and_set(self, on)
        if state is None:
            return
        new = health.fast_check(state)
        self.checks = [new if c.name == new.name else c for c in self.checks]
        self._fill(self.checks)
        for it in self.tree.findItems(new.name, Qt.MatchContains | Qt.MatchRecursive, 0):
            self.tree.setCurrentItem(it)

    # ----------------------------------------------------------------- clé de récupération
    def _show_key(self) -> None:
        def done(keys: list[str]) -> None:
            if not keys:
                QMessageBox.information(self, "Clé de récupération", "Aucune clé de récupération (mot de passe "
                                        "numérique) n'est enregistrée pour le disque système.")
                return
            box = QMessageBox(self)
            box.setWindowTitle("Clé de récupération")
            box.setText("Clé(s) de récupération du disque système :\n\n" + "\n".join(keys)
                        + "\n\nNotez-la sur papier ou dans un endroit qui n'est pas ce PC (si Windows la "
                        "demande, ce PC sera justement verrouillé). SUpCleaner ne l'enregistre nulle part.")
            box.setTextInteractionFlags(Qt.TextSelectableByMouse)
            box.exec()
        workers.start(self, repair.recovery_keys, on_done=done,
                      on_error=lambda m: QMessageBox.warning(self, "Clé de récupération", f"Lecture impossible : {m}"))

    # ----------------------------------------------------------------- réparation
    def _repair(self) -> None:
        if self.repairing:
            return
        if QMessageBox.question(
                self, "Réparer Windows",
                "SUpCleaner va lancer les deux outils de réparation de Microsoft, dans l'ordre recommandé :\n\n"
                "1. DISM répare la copie de référence de Windows en téléchargeant les bons fichiers depuis "
                "Windows Update (connexion Internet nécessaire).\n"
                "2. SFC compare chaque fichier système à cette référence et remplace ceux qui sont abîmés.\n\n"
                "Durée : souvent 10 à 30 minutes. Le PC reste utilisable, mais ne l'éteignez pas pendant "
                "l'opération. Vos documents et programmes ne sont pas touchés.\n\nLancer la réparation ?"
        ) != QMessageBox.Yes:
            return
        self.repairing = True
        self.cancel.clear()
        self.btn_repair.setEnabled(False); self.btn_stop.setEnabled(True)
        self.rep.show(); self.log.clear(); self.rep_bar.setValue(0)
        self._last_step = -1
        self._lines = repair.LineBuffer()

        def run(progress):
            return repair.run(lambda i, p, t: progress(json.dumps([i, p, t])), self.cancel)
        workers.start(self, run, pass_progress=True, show_busy=False, on_progress=self._rep_progress,
                      on_done=self._rep_done, on_error=self._rep_error)

    def _rep_progress(self, payload: str) -> None:
        i, pct, text = json.loads(payload)
        if i != self._last_step:
            self._flush_lines()
            self._last_step = i
            title = repair.STEPS[i][0]
            self.rep_step.setText(f"Étape {i + 1} sur {len(repair.STEPS)} : {title}")
            self.log.appendPlainText(f"--- {title}")
        if pct is not None:
            self.rep_bar.setValue(int(pct))
        for line in log_lines("\n".join(self._lines.feed(text))):
            self.log.appendPlainText(line)

    def _flush_lines(self) -> None:
        if hasattr(self, "_lines"):
            for line in log_lines("\n".join(self._lines.flush())):
                self.log.appendPlainText(line)

    def _stop(self) -> None:
        self.cancel.set()
        self.btn_stop.setEnabled(False)
        self.rep_step.setText(self.rep_step.text() + "  (arrêt après cette étape)")

    def _end_repair(self) -> None:
        self.repairing = False
        self.btn_repair.setEnabled(self.is_admin); self.btn_stop.setEnabled(False)

    def _rep_error(self, msg: str) -> None:
        self._end_repair()
        self.log.appendPlainText(f"Erreur : {msg}")

    def _rep_done(self, results: list[repair.StepResult]) -> None:
        self._end_repair()
        self.rep_bar.setValue(100)
        self._flush_lines()
        lines = [f"{'✅' if r.ok else '❌'} {r.title} : {r.summary}" for r in results]
        if len(results) < len(repair.STEPS) and self.cancel.is_set():
            lines.append("Arrêté à votre demande.")
        self.rep_step.setText("Réparation terminée.")
        self.log.appendPlainText("--- Résultat")
        for line in lines:
            self.log.appendPlainText(line)
        if repair.needs_reinstall(results):
            if QMessageBox.question(
                    self, "Réparer Windows", "\n".join(lines)
                    + "\n\nDISM n'a pas trouvé de fichiers de référence pour votre version de Windows. La "
                    "réparation prévue par Microsoft dans ce cas : Paramètres > Système > Récupération > "
                    "« Résoudre les problèmes à l'aide de Windows Update » > « Réinstaller maintenant ». Windows "
                    "se réinstalle dans sa version actuelle en gardant applications, fichiers et réglages "
                    "(compter environ une heure, PC branché sur secteur et connecté).\n\nOuvrir la page "
                    "Récupération ?") == QMessageBox.Yes:
                QDesktopServices.openUrl(QUrl("ms-settings:recovery"))
            return
        QMessageBox.information(self, "Réparer Windows", "\n".join(lines)
                                + "\n\nRedémarrez le PC, puis relancez le bilan pour vérifier.")
