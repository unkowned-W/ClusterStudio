"""Native picker limited to files created by this workspace's filter runs."""
from pathlib import Path
from filter_workflow import RUNS, RUN_ID, InputError

FILES = {'merge': {'filtered.gcd', 'structures_snapshot.csv'},
         'export': {'structures_scope.csv'}, 'download': {'structures_scope.csv'}, 'cards': {'structures_scope.csv'}}


def validate_selection(path: str, purpose: str, runs: Path = RUNS) -> dict:
    if purpose not in FILES:
        raise InputError('文件用途无效')
    candidate = Path(path)
    if not candidate.is_file() or candidate.is_symlink() or candidate.name not in FILES[purpose]:
        raise InputError('请选择本项目筛选批次的正确文件')
    if candidate.parent.name != 'list' or not RUN_ID.fullmatch(candidate.parent.parent.name):
        raise InputError('请选择筛选批次 list 文件夹中的文件')
    expected = runs.resolve() / candidate.parent.parent.name / 'list' / candidate.name
    if candidate.resolve() != expected or candidate.parent.resolve() != expected.parent:
        raise InputError('所选文件不属于本项目筛选批次')
    if purpose in {'export', 'download', 'cards'} and not (expected.parent / 'structures_snapshot.csv').is_file():
        raise InputError('本批筛选快照不存在')
    return {'run_id': candidate.parent.parent.name, 'path': str(expected)}


def latest(purpose: str, runs: Path = RUNS) -> dict:
    if purpose not in FILES:
        raise InputError('文件用途无效')
    # Only filter runs are eligible; query/CIF/download logs are never shown.
    if not runs.is_dir():
        raise InputError('没有可用的筛选批次')
    for directory in sorted(runs.glob('*-filter-*'), reverse=True):
        folder = directory / 'list'
        if purpose == 'merge' and not all((folder / name).is_file() for name in
                                          ('filtered.gcd', 'structures_snapshot.csv', 'snapshot_gcd.sha256')):
            continue
        for name in ('structures_scope.csv',) if purpose != 'merge' else ('filtered.gcd',):
            candidate = folder / name
            if candidate.is_file():
                try:
                    return validate_selection(str(candidate), purpose, runs)
                except InputError:
                    continue
    raise InputError('没有符合此步骤的筛选批次文件；请先筛选并合并')


def browse(purpose: str, runs: Path = RUNS) -> dict:
    if purpose not in FILES:
        raise InputError('文件用途无效')
    import tkinter as tk
    from tkinter import filedialog
    root = tk.Tk()
    root.withdraw()
    root.attributes('-topmost', True)
    try:
        try:
            initial = runs / latest(purpose, runs)['run_id'] / 'list'
        except InputError:
            initial = runs
        path = filedialog.askopenfilename(parent=root, title='选择筛选批次文件',
                                           initialdir=str(initial), filetypes=[('批次文件', '*.gcd *.csv')])
    finally:
        root.destroy()
    return validate_selection(path, purpose, runs) if path else {'run_id': '', 'path': ''}





