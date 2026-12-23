"""Lanceur : double-clic ou « python run.py ». Ajoute --admin pour l'élévation UAC."""
import sys

from supcleaner.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
