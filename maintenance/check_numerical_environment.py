"""Fail CI if installed numerical packages differ from the shared exact pins."""
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path


CONTRACT = Path(__file__).resolve().parents[1] / 'requirements-numerical.txt'


def check(contract=CONTRACT):
    failures = []
    checked = {}
    for raw in Path(contract).read_text().splitlines():
        line = raw.split('#', 1)[0].strip()
        if not line:
            continue
        name, separator, expected = line.partition('==')
        if not separator or not name.strip() or not expected.strip():
            raise ValueError(f'Exacte versiepin vereist: {line}')
        name, expected = name.strip(), expected.strip()
        try:
            installed = version(name)
        except PackageNotFoundError:
            installed = 'missing'
        checked[name] = installed
        if installed != expected:
            failures.append(f'{name}: verwacht {expected}, geïnstalleerd {installed}')
    if not checked:
        raise ValueError('Leeg numeriek dependencycontract')
    if failures:
        raise RuntimeError('Numerieke omgeving wijkt af:\n' + '\n'.join(failures))
    return checked


def main():
    for name, installed in check().items():
        print(f'{name}=={installed}')


if __name__ == '__main__':
    main()
