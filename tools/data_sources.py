"""Download pinned inputs without storing raw data in Git."""

import argparse
import hashlib
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SOURCES = {'hillstrom.csv': ('http://www.minethatdata.com/Kevin_Hillstrom_MineThatData_E-MailAnalytics_DataMiningChallenge_2008.03.20.csv',
                   '0e5893329d8b93cefecc571777672028290ab69865718020c78c7284f291aece')}


def file_hash(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify(path: Path) -> str:
    actual = file_hash(path)
    _, expected = SOURCES[path.name]
    if actual != expected:
        raise ValueError(f"{path.name}: SHA-256 {actual}, expected {expected}")
    return actual


def download(data_dir: Path, name: str) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    dest = data_dir / name
    if dest.exists():
        verify(dest)
        print(f"Verified {dest.name}")
        return
    url, expected = SOURCES[name]
    partial = dest.with_suffix(dest.suffix + ".part")
    try:
        subprocess.run(
            ["curl", "--fail", "--location", "--silent", "--show-error", "--retry", "2",
             "--output", str(partial), url],
            check=True,
        )
        if file_hash(partial) != expected:
            raise ValueError(f"Unexpected SHA-256 for {name}; input was not accepted")
        partial.replace(dest)
        print(f"Downloaded {dest.name} ({dest.stat().st_size:,} bytes)")
    finally:
        partial.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", nargs="*", choices=tuple(SOURCES), metavar="SOURCE")
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    args = parser.parse_args()
    for name in args.sources or SOURCES:
        download(args.data_dir, name)


if __name__ == "__main__":
    main()
