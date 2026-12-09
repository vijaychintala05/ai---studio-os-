"""The generated "Every table" index of ONTOLOGY.md, read from the models themselves.

Before the Dec 2026 audit the drift test pinned 24 of about 170 tables, so a new table could be added without anyone
(person or AI agent) seeing it in the business map. This block lists every table, grouped by the module that defines it,
and tests/test_ontology_map.py fails when the block in ONTOLOGY.md is not the one generated here.

Refresh it after adding a table:  python -m studioos.ontology_tables --write
"""
from __future__ import annotations

import sys
from collections import defaultdict
from pathlib import Path

START, END = '<!-- table-index:start -->', '<!-- table-index:end -->'
ONTOLOGY = Path(__file__).resolve().parent.parent / 'ONTOLOGY.md'


def tables_by_module() -> dict[str, list[str]]:
    from . import main  # noqa: F401  (loads every model module)
    from .db import Base

    owner = {}
    for mapper in Base.registry.mappers:
        for table in mapper.tables:
            owner.setdefault(table.name, mapper.class_.__module__)
    grouped = defaultdict(list)
    for name in Base.metadata.tables:
        grouped[owner.get(name, 'studioos.db')].append(name)
    return {module: sorted(names) for module, names in sorted(grouped.items())}


def block() -> str:
    grouped = tables_by_module()
    total = sum(len(names) for names in grouped.values())
    lines = [START, f'{total} tables. Generated from the models by `python -m studioos.ontology_tables --write`; '
             'do not edit by hand. A table listed here but not described above is still part of StudioOS: describe it '
             'above when it holds business records.', '', '| Module | Tables |', '| --- | --- |']
    for module, names in grouped.items():
        path = module.replace('.', '/') + '.py'
        lines.append(f'| `{path}` | ' + ', '.join(f'`{n}`' for n in names) + ' |')
    lines.append(END)
    return '\n'.join(lines)


def current() -> str:
    text = ONTOLOGY.read_text(encoding='utf-8')
    if START not in text or END not in text:
        return ''
    return text[text.index(START):text.index(END) + len(END)]


def write() -> None:
    text = ONTOLOGY.read_text(encoding='utf-8')
    new = block()
    if START in text and END in text:
        text = text[:text.index(START)] + new + text[text.index(END) + len(END):]
    else:
        text = text.rstrip('\n') + '\n\n## 7. Every table\n\n' + new + '\n'
    ONTOLOGY.write_text(text, encoding='utf-8')


if __name__ == '__main__':
    if '--write' in sys.argv:
        write()
    else:
        print(block())
