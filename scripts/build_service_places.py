"""Rebuild the offline municipal lookup from the Census Bureau 2025 Gazetteer.

https://www.census.gov/geographies/reference-files/time-series/geo/gazetteer-files.2025.html
"""
import csv
from io import BytesIO, TextIOWrapper
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

BASE = "https://www2.census.gov/geo/docs/maps-data/data/gazetteer/2025_Gazetteer/"
OUTPUT = Path(__file__).resolve().parents[1] / "asklit/hosted/service_places.tsv"
STATES = {"MA", "CT", "PA", "NJ"}


def records(kind):
    with urlopen(f"{BASE}2025_Gaz_{kind}_national.zip", timeout=30) as response:
        archive = BytesIO(response.read())
    with ZipFile(archive) as data, data.open(data.namelist()[0]) as source:
        yield from csv.DictReader(TextIOWrapper(source, encoding="utf-8-sig"), delimiter="|")


def build_zip_states():
    """Use only Census ZIP areas with a single state across all intersecting counties."""
    url = "https://www2.census.gov/geo/docs/maps-data/data/rel2020/zcta520/tab20_zcta520_county20_natl.txt"
    states = {r["GEOID"][:2]: r["USPS"] for r in records("counties")}
    areas = {}
    with urlopen(url, timeout=30) as response:
        for row in csv.DictReader(TextIOWrapper(response, encoding="utf-8-sig"), delimiter="|"):
            zipcode = row["GEOID_ZCTA5_20"]
            if zipcode and int(row["AREALAND_PART"]):
                areas.setdefault(zipcode, set()).add(states.get(row["GEOID_COUNTY_20"][:2]))
    with OUTPUT.with_name("service_zip_states.txt").open("w", encoding="utf-8") as output:
        for state in sorted(STATES):
            codes = sorted(zipcode for zipcode, matches in areas.items() if matches == {state})
            for start in range(0, len(codes), 16):
                print(state, *codes[start:start + 16], file=output)


def main():
    counties = {r["GEOID"]: r["NAME"] for r in records("counties")}
    places = sorted(
        (r["USPS"], r["NAME"], counties[r["GEOID"][:5]], r["INTPTLAT"], r["INTPTLONG"])
        for r in records("cousubs") if r["USPS"] in STATES and r["FUNCSTAT"] in {"A", "C", "F"}
        and not r["NAME"].endswith("not defined")
    )
    with OUTPUT.open("w", encoding="utf-8", newline="") as output:
        writer = csv.writer(output, delimiter="\t", lineterminator="\n")
        writer.writerow(["state", "municipality", "county", "latitude", "longitude"])
        writer.writerows(places)
    build_zip_states()


if __name__ == "__main__":
    main()
