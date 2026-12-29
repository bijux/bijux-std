#!/usr/bin/env python3
"""Load only the adjacent installed repository presentation package."""
import importlib.util
from pathlib import Path
import sys

path = Path(__file__).resolve().with_name('bijux_readme')
spec = importlib.util.spec_from_file_location('bijux_readme_installed', path/'__init__.py',
                                            submodule_search_locations=[str(path)])
module = importlib.util.module_from_spec(spec); sys.modules[spec.name] = module; spec.loader.exec_module(module)
from bijux_readme_installed.cli import main

if __name__ == '__main__': raise SystemExit(main())
