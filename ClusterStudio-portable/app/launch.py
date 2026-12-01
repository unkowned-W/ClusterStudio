"""Start the local workbench with the selected CSD Python environment."""
from __future__ import annotations

import argparse
import os
import subprocess
from pathlib import Path

from csd_environment import configured_home, validate, worker_environment


def main() -> int:
    parser = argparse.ArgumentParser(description='Start Cluster Studio with CSD Python')
    parser.add_argument('--port', type=int, default=8790)
    args = parser.parse_args()
    home = validate(configured_home())
    env = dict(os.environ, **worker_environment(home))
    env['CSD_HOME'] = str(home.parent.parent)
    print(f'Using CSD Python: {home / "miniconda" / "python.exe"}', flush=True)
    try:
        return subprocess.call([str(home / 'miniconda' / 'python.exe'),
                                str(Path(__file__).resolve().parent / 'server.py'),
                                '--port', str(args.port)], env=env)
    except KeyboardInterrupt:
        return 0


if __name__ == '__main__':
    raise SystemExit(main())
