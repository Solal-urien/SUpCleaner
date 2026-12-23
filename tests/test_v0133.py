"""0.13.3 : les tests ne touchent jamais au vrai PC (voir isolated_pc dans conftest.py)."""
import os
from pathlib import Path

import pytest

from conftest import PC_DIRS
from supcleaner import uninstaller
from supcleaner.core import fs, registry


def test_windows_folders_point_to_an_empty_fake_pc():
    assert all(not any(Path(os.environ[v]).iterdir()) for v in PC_DIRS)
    fake = str(Path(os.environ["PUBLIC"]).parent)
    dirs = uninstaller._shortcut_dirs() + uninstaller._bases()
    assert dirs and all(str(d).startswith(fake) for d in dirs)


def test_deleting_outside_the_temporary_folder_is_refused():
    outside = Path(os.path.abspath(os.sep)) / "dossier-inexistant" / "x.txt"
    for remove in (fs.delete_file, fs.send_to_recycle_bin):
        with pytest.raises(pytest.fail.Exception, match="vrai fichier"):
            remove(outside)


def test_real_registry_is_read_only():
    for call in (lambda r: r.delete_tree("HKCU", "Software\\X"), lambda r: r.delete_value("HKCU", "Software", "x"),
                 lambda r: r.set_string("HKCU", "Software", "x", "y")):
        with pytest.raises(pytest.fail.Exception, match="vrai registre"):
            call(registry.Registry())
