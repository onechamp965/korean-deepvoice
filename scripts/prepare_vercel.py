#!/usr/bin/env python3
"""Prepare a minimal Vercel upload without recordings, keys, weights or training deps."""
import argparse
from pathlib import Path
import shutil

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument('--output', required=True)
args = parser.parse_args()
out = Path(args.output).resolve()
if out.exists():
    raise SystemExit('Output must be a new directory.')
out.mkdir(parents=True)
for folder in ('app', 'web'):
    shutil.copytree(root / folder, out / folder, ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
for name in ('requirements.txt', 'vercel.json'):
    shutil.copy2(root / 'deploy/vercel' / name, out / name)
(out / 'main.py').write_text('from app.main import app\n')
(out / '.python-version').write_text('3.12\n')
print(out)
