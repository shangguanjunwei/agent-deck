#!/usr/bin/env python3
"""Bundle only the managed computer runtime. Rebuild with Python 3.9+."""
import argparse
import hashlib
from pathlib import Path
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from install import PAYLOAD, VERSION, check_files


def bundle(target):
    check_files()
    if len(set(PAYLOAD)) != len(PAYLOAD):
        raise ValueError('Duplicate entry in PAYLOAD')
    target.mkdir(parents=True, exist_ok=True)
    filename = 'AgentDeck-Setup-' + VERSION + '.zip'
    with tempfile.TemporaryDirectory(dir=target) as folder:
        archive = Path(folder) / filename
        with zipfile.ZipFile(archive, 'w', compression=zipfile.ZIP_DEFLATED) as z:
            for name in sorted(PAYLOAD):
                f = ROOT / name
                data = f.read_bytes()
                if f.suffix in ('.cmd', '.command', '.sh', '.py', '.md', '.txt', '.html',
                                '.js', '.css', '.yaml') or name in ('LICENSE', 'app/portable'):
                    data = data.replace(b'\r\n', b'\n')
                    if f.suffix == '.cmd':
                        data = data.replace(b'\n', b'\r\n')
                info = zipfile.ZipInfo('AgentDeck/' + name, (2026, 1, 1, 0, 0, 0))
                info.create_system = 3
                mode = 0o755 if f.suffix in ('.sh', '.command') else 0o644
                info.external_attr = (0o100000 | mode) << 16
                z.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
        with zipfile.ZipFile(archive) as z:
            if z.testzip() or z.namelist() != ['AgentDeck/' + p for p in sorted(PAYLOAD)]:
                raise ValueError('Invalid desktop archive')
        archive.replace(target / filename)
    return target / filename


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, default=ROOT / 'dist')
    args = parser.parse_args()
    path = bundle(args.out.resolve())
    print(hashlib.sha256(path.read_bytes()).hexdigest(), path.name)


if __name__ == '__main__':
    main()
