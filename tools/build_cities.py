"""Builds `parcours/data/cities.csv`: the cities whose English and French
names differ and that are likely on an academic or artistic CV. Run by
hand, rarely; `parco` itself never contacts these sources.

- GeoNames (https://www.geonames.org, CC BY 4.0) gives the names.
- ROR, the Research Organization Registry (https://ror.org, CC0), tells
  which cities have research organizations.

Fixes go in `city_corrections.csv`, next to this script, and never in the
table itself: the next build would lose them."""

import argparse
import csv
import io
import json
import shutil
import tempfile
import urllib.request
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import NamedTuple

_FIELDS = ["city_en", "city_fr", "country"]
_TOOLS = Path(__file__).resolve().parent
_COUNTRIES = _TOOLS.parent / "parcours" / "data" / "countries.csv"
_GEONAMES = "https://download.geonames.org/export/dump/"
# Every ROR release; Zenodo answers with the latest.
_ROR_RECORD = "https://zenodo.org/api/records/6347574"
_ROR_FILE = "ror.zip"

# Districts, and places that are abandoned, destroyed or historical.
_NOT_CITIES = {"PPLX", "PPLH", "PPLQ", "PPLW", "PPLCH"}
# ISO codes of the countries GeoNames names otherwise than our table.
_COUNTRY_NAMES = {
    "CI": "Côte d’Ivoire", "NL": "Netherlands", "PS": "Palestine", "RE": "Réunion", "TL": "Timor-Leste",
    "VA": "Vatican City",
}


class City(NamedTuple):
    name: str
    code: str
    country: str
    population: int


class AltName(NamedTuple):
    id: int
    language: str
    text: str
    preferred: bool


def read_cities(lines) -> dict[str, City]:
    """GeoNames' `cities500.txt`, by GeoNames id."""
    cities = {}
    for line in lines:
        cells = line.rstrip("\n").split("\t")
        if cells[7] not in _NOT_CITIES:
            cities[cells[0]] = City(cells[1], cells[7], cells[8], int(cells[14] or 0))
    return cities


def read_names(lines, wanted) -> dict[str, list[AltName]]:
    """The English and French names of `wanted` cities in GeoNames'
    `alternateNamesV2.txt`, without colloquial, historic or former ones."""
    names = defaultdict(list)
    for line in lines:
        if "\ten\t" not in line and "\tfr\t" not in line:
            continue  # most of 18 million lines
        cells = line.rstrip("\n").split("\t")
        cells += [""] * (10 - len(cells))
        id_, city, language, text, preferred, _, colloquial, historic, _, until = cells[:10]
        if city in wanted and language in ("en", "fr") and colloquial != "1" and historic != "1" and not until:
            names[city].append(AltName(int(id_), language, text.strip(), preferred == "1"))
    return dict(names)


def read_countries(lines, known: set[str]) -> dict[str, str]:
    """`{ISO code: name in our country table}` from `countryInfo.txt`."""
    countries = {}
    for line in lines:
        if line.startswith("#"):
            continue
        cells = line.split("\t")
        name = _COUNTRY_NAMES.get(cells[0], cells[4].strip())
        if name in known:
            countries[cells[0]] = name
    return countries


def count_organizations(records) -> dict[str, int]:
    """Active ROR organizations per GeoNames id."""
    return dict(Counter(
        str(place["geonames_id"]) for record in records if record["status"] == "active" for place in record["locations"]
    ))


def choose_names(main: str, names: list[AltName]) -> tuple[str, str] | None:
    """`(English, French)` when they differ, else None. In each language a
    preferred name comes first, then the oldest one. The next ones are
    never tried: they are variants like "L.A." or "Sydney City"."""
    ranked = sorted(names, key=lambda name: (not name.preferred, name.id))
    french = next((name.text for name in ranked if name.language == "fr"), None)
    english = next((name.text for name in ranked if name.language == "en"), main)
    return (english, french) if french and french != english else None


def select(cities: dict[str, City], organizations: dict[str, int], minimum: int) -> set[str]:
    """Each country's capital and largest city, and every city with
    `minimum` organizations."""
    largest: dict[str, str] = {}
    for id_, city in cities.items():
        if city.country not in largest or city.population > cities[largest[city.country]].population:
            largest[city.country] = id_
    capitals = {id_ for id_, city in cities.items() if city.code == "PPLC"}
    return capitals | set(largest.values()) | {id_ for id_ in cities if organizations.get(id_, 0) >= minimum}


def _pair(row: dict) -> tuple[str, str]:
    return row["country"].casefold(), row["city_en"].casefold()


def build_rows(
    cities: dict[str, City], names: dict[str, list[AltName]], kept: set[str], countries: dict[str, str],
) -> list[dict]:
    rows = {}
    for id_ in sorted(kept, key=lambda id_: cities[id_].population):
        city = cities[id_]
        chosen = choose_names(city.name, names.get(id_, []))
        if chosen is None or city.country not in countries:
            continue
        row = dict(zip(_FIELDS, (*chosen, countries[city.country])))
        rows[_pair(row)] = row
    return [rows[pair] for pair in sorted(rows)]


def apply_corrections(rows: list[dict], corrections: list[dict]) -> list[dict]:
    """A correction replaces the row of the same English name and country,
    adds a new one, or removes it when its French name is blank."""
    corrected = {_pair(row): row for row in rows}
    for correction in corrections:
        if correction["city_fr"]:
            corrected[_pair(correction)] = {name: correction[name] for name in _FIELDS}
        else:
            corrected.pop(_pair(correction), None)
    return [corrected[pair] for pair in sorted(corrected)]


def _download(url: str, path: Path) -> Path:
    if not path.is_file():
        print(f"Downloading {url}")
        partial = path.with_name(path.name + ".part")
        with urllib.request.urlopen(url) as response, open(partial, "wb") as fh:
            shutil.copyfileobj(response, fh)
        partial.rename(path)
    return path


def _download_ror(cache: Path) -> Path:
    path = cache / _ROR_FILE
    if path.is_file():
        return path
    with urllib.request.urlopen(_ROR_RECORD) as response:
        record = json.load(response)
    return _download(next(f["links"]["self"] for f in record["files"] if f["key"].endswith(".zip")), path)


def _zipped_lines(path: Path, member: str):
    with zipfile.ZipFile(path) as archive, archive.open(member) as fh:
        yield from io.TextIOWrapper(fh, encoding="utf-8")


def _read_csv(path: Path) -> list[dict]:
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def build(cache: Path, minimum: int) -> list[dict]:
    cities_zip = _download(_GEONAMES + "cities500.zip", cache / "cities500.zip")
    names_zip = _download(_GEONAMES + "alternateNamesV2.zip", cache / "alternateNamesV2.zip")
    countries_txt = _download(_GEONAMES + "countryInfo.txt", cache / "countryInfo.txt")

    with zipfile.ZipFile(_download_ror(cache)) as archive:
        # Releases older than v2.0 also hold a file in the previous format.
        member = sorted(name for name in archive.namelist() if name.endswith(".json"))[-1]
        with archive.open(member) as fh:
            organizations = count_organizations(json.load(fh))

    cities = read_cities(_zipped_lines(cities_zip, "cities500.txt"))
    kept = select(cities, organizations, minimum)
    names = read_names(_zipped_lines(names_zip, "alternateNamesV2.txt"), kept)
    with open(countries_txt, encoding="utf-8") as fh:
        countries = read_countries(fh, {row["en"] for row in _read_csv(_COUNTRIES)})
    left_out = {cities[id_].country for id_ in kept} - set(countries)
    print(f"Left out, for lack of a row in {_COUNTRIES.name}: {', '.join(sorted(left_out))}")
    return apply_corrections(build_rows(cities, names, kept, countries), _read_csv(_TOOLS / "city_corrections.csv"))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    parser.add_argument("output", type=Path, help="CSV file to write, normally parcours/data/cities.csv")
    parser.add_argument("--cache", type=Path, default=None, help="folder that keeps the downloads (over 300 MB) for the next run")
    parser.add_argument("--min-organizations", type=int, default=3, help="ROR organizations a city needs to be kept")
    args = parser.parse_args()

    with tempfile.TemporaryDirectory() as scratch:
        cache = args.cache or Path(scratch)
        cache.mkdir(parents=True, exist_ok=True)
        rows = build(cache, args.min_organizations)
    with open(args.output, "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=_FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(f"{len(rows)} cities written to {args.output}")


if __name__ == "__main__":
    main()
