"""Download pinned inputs without storing raw data in Git."""

import argparse
import hashlib
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SOURCES = {
    "hillstrom.csv": (
        "http://www.minethatdata.com/Kevin_Hillstrom_MineThatData_E-MailAnalytics_DataMiningChallenge_2008.03.20.csv",
        "0e5893329d8b93cefecc571777672028290ab69865718020c78c7284f291aece",
    ),
    "bpi2019.xes": (
        "https://data.4tu.nl/file/35ed7122-966a-484e-a0e1-749b64e3366d/864493d1-3a58-47f6-ad6f-27f95f995828?download=1",
        "af63bc687fc4152f2123b05c3af7772b37ef3fce2d3f67f812666c9e356baae7",
    ),
}
BTS_ZIP_URL = (
    "https://transtats.bts.gov/PREZIP/"
    "On_Time_Marketing_Carrier_On_Time_Performance_Beginning_January_2018_2024_{}.zip"
)
BTS_HASHES = {
    6: "b965e1df3f4042c8d2d8bdcb29320295d6c9180b571cf9e21ab8f9438aee02da",
    7: "b1b2dac29ad2d1e3bc52d5151ca43b1ee0d3e0e1c2a941b974f68bef3dd186ad",
    8: "1ca5f66b20a55ab993e10f51ce8c652abd4f56336dc77e8c6b6e86e7c33c6b8e",
}
SOURCES.update(
    {
        f"bts-2024-{month:02d}.zip": (BTS_ZIP_URL.format(month), checksum)
        for month, checksum in BTS_HASHES.items()
    }
)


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
