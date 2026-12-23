"""Where the program's own files are (what MiniDisc Manager's natural_voice.py asks for)."""
import os
import sys

HERE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
