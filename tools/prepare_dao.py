"""Stage only the pinned GX and matching runtime inputs for server/install.sh."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]
SINGLE = """gx/src/bazi_universal_120_v2.py gx/src/universal_backend.py
gx/rules/universal_source_locations.json gx/rules/y1212.tsv
gx/y1212.py gx/y1212_compare.py gx/y1212_match.py gx/y1212_seat.py gx/y1212_curve.py
llm/reading_context.py llm/reading_notes.py llm/solar_terms.json""".split()


def expected():
    for name in SINGLE:
        yield Path('alg', name), sha256((ROOT/name).read_bytes()).hexdigest()
    for row in (ROOT/'tools/dao_relations.sha256').read_text().splitlines():
        digest, name = row.split()
        path = Path(name)
        if path.is_absolute() or '..' in path.parts:
            raise ValueError(name)
        yield Path('relations', path), digest


def stage(target, relations, aggregate):
    if (target/'alg').exists() or (target/'relations').exists():
        raise SystemExit('请使用还没有算核目录的暂存路径。')
    entries = []
    for relative, digest in expected():
        name = Path(*relative.parts[1:])
        source = (ROOT if relative.parts[0] == 'alg' else relations) / name
        if name.name == 'reading.json' and aggregate:
            source = aggregate
        if not source.is_file() or sha256(source.read_bytes()).hexdigest() != digest:
            raise SystemExit(f'请核对独立运行包或修订号，缺失或不符的文件为 {relative}')
        entries.append((relative, source, digest))
    for relative, source, _ in entries:
        dest = target/relative
        dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(source, dest)
    (target/'dao.sha256').write_text(''.join(f'{h}  {p}\n' for p, _, h in entries))
    print(f'已核验并复制 {len(entries)} 个算核文件。')


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('target', type=Path)
    p.add_argument('--relations', type=Path, required=True, help='GX-Relations-3.0-lab 独立工作区或封存的运行包')
    p.add_argument('--aggregate', type=Path, help='独立封存的 reading.json 汇总参数')
    args = p.parse_args()
    stage(args.target, args.relations, args.aggregate)
