#!/usr/bin/env python3
"""
ATS Resume Review & Optimization Engine
=======================================
Universal entry point for the ATS Checker system.
Can run as:
  1. Interactive Console Wizard: python ats_app.py
  2. Graphical User Interface:   python ats_app.py --gui (or python ats_checker_gui.py)
  3. Direct CLI Command:         python ats_app.py scan resume.pdf --jd job.txt
"""
import sys

def main():
    if len(sys.argv) == 1:
        # No arguments given: start the interactive console wizard
        from ats_checker.interactive import interactive_main
        interactive_main()
    elif len(sys.argv) == 2 and sys.argv[1] in ("--gui", "-g"):
        from ats_checker.gui import main as gui_main
        gui_main()
    elif len(sys.argv) == 2 and sys.argv[1] in ("--interactive", "-i"):
        from ats_checker.interactive import interactive_main
        interactive_main()
    else:
        # Pass arguments directly to the CLI parser
        from ats_checker.cli import main as cli_main
        cli_main()

if __name__ == "__main__":
    main()
