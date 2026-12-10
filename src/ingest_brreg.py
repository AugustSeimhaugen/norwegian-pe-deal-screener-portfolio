"""Download, inspect, clean, and import the Brreg entity inventory CSV."""

from __future__ import annotations

import argparse
import csv
import gzip
import logging
import re
import shutil
import unicodedata
from collections.abc import Iterator, Sequence
from pathlib import Path

import pandas as pd
import requests

from src.config import BRREG_CSV_URL, DATABASE_PATH, DEFAULT_CSV_PATH
from src.database import (
    COMPANY_COLUMNS,
    COUNTY_NAMES,
    backfill_derived_counties,
    connect,
    initialize_database,
    replace_companies,
    utc_now_iso,
)


LOGGER = logging.getLogger(__name__)
GZIP_MAGIC = b"\x1f\x8b"

# Keys are our stable internal names. Values are normalized versions of known
# Brreg headings, ordered from most to least specific.
COLUMN_ALIASES: dict[str, tuple[str, ...]] = {
    "org_number": ("organisasjonsnummer", "orgnummer", "org_number"),
    "name": ("navn", "name"),
    "org_form_code": (
        "organisasjonsform_kode",
        "organisasjonsformkode",
        "org_form_code",
    ),
    "org_form_description": (
        "organisasjonsform_beskrivelse",
        "organisasjonsformbeskrivelse",
        "org_form_description",
    ),
    "municipality": (
        "forretningsadresse_kommune",
        "postadresse_kommune",
        "kommune",
        "municipality",
    ),
    "municipality_number": (
        "forretningsadresse_kommunenummer",
        "postadresse_kommunenummer",
        "kommunenummer",
        "municipality_number",
    ),
    "county": (
        "forretningsadresse_fylke",
        "postadresse_fylke",
        "fylke",
        "county",
    ),
    "county_number": (
        "forretningsadresse_fylkesnummer",
        "postadresse_fylkesnummer",
        "fylkesnummer",
        "county_number",
    ),
    "nace_code": (
        "naeringskode1_kode",
        "naeringskode_kode",
        "naeringskode",
        "nace_code",
    ),
    "nace_description": (
        "naeringskode1_beskrivelse",
        "naeringskode_beskrivelse",
        "nace_description",
    ),
    "registered_date": (
        "registreringsdato_enhetsregisteret",
        "registreringsdatoenhetsregisteret",
        "registreringsdato",
        "registered_date",
    ),
    "is_vat_registered": (
        "registrert_i_merverdiavgiftsregisteret",
        "registrertimerverdiavgiftsregisteret",
        "registrert_i_mva_registeret",
        "registrert_i_mvaregisteret",
        "registrertimvaregisteret",
        "mva_registrert",
        "is_vat_registered",
    ),
    "is_employer": (
        "registrert_i_arbeidsgiverregisteret",
        "registrertiarbeidsgiverregisteret",
        # The current Brreg v2 inventory no longer exposes an employer-register
        # flag. This is its documented replacement operational signal.
        "har_registrert_antall_ansatte",
        "is_employer",
    ),
    "is_bankrupt": ("konkurs", "is_bankrupt"),
    "is_under_liquidation": (
        "under_avvikling",
        "underavvikling",
        "is_under_liquidation",
    ),
    "is_under_forced_liquidation": (
        "under_tvangsavvikling_eller_tvangsopplosning",
        "undertvangsavviklingellertvangsopplosning",
        "is_under_forced_liquidation",
    ),
    "website": ("hjemmeside", "website", "nettsted"),
    "postal_address": ("postadresse_adresse", "postadresse", "postal_address"),
    "business_address": (
        "forretningsadresse_adresse",
        "forretningsadresse",
        "business_address",
    ),
}

ADDRESS_PARTS = {
    "postal_address": (
        ("postadresse_adresse", "postadresse"),
        ("postadresse_postnummer",),
        ("postadresse_poststed",),
    ),
    "business_address": (
        ("forretningsadresse_adresse", "forretningsadresse"),
        ("forretningsadresse_postnummer",),
        ("forretningsadresse_poststed",),
    ),
}

TRUE_VALUES = {"1", "true", "yes", "y", "ja", "j"}
FALSE_VALUES = {"0", "false", "no", "n", "nei"}


def normalize_column_name(name: object) -> str:
    """Convert Brreg headings (including camelCase and Norwegian letters) to snake case."""

    text = str(name).strip().lstrip("\ufeff")
    # Two passes handle both regular camelCase and one-letter words such as the
    # Norwegian "I" in ``registrertIMerverdiavgiftsregisteret``.
    text = re.sub(r"(.)([A-ZÆØÅ][a-zæøå]+)", r"\1_\2", text)
    text = re.sub(r"([a-zæøå0-9])([A-ZÆØÅ])", r"\1_\2", text)
    text = text.translate(str.maketrans({"æ": "ae", "Æ": "ae", "ø": "o", "Ø": "o", "å": "a", "Å": "a"}))
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def normalized_headers(columns: Sequence[object]) -> list[str]:
    """Normalize headings and make collisions explicit instead of silently guessing."""

    normalized = [normalize_column_name(column) for column in columns]
    duplicates = sorted({name for name in normalized if normalized.count(name) > 1})
    if duplicates:
        raise ValueError(f"Column names collide after cleaning: {', '.join(duplicates)}")
    return normalized


def _first_existing(frame: pd.DataFrame, aliases: Sequence[str]) -> pd.Series:
    for alias in aliases:
        if alias in frame.columns:
            return frame[alias].astype("string")
    return pd.Series(pd.NA, index=frame.index, dtype="string")


def _clean_text(series: pd.Series) -> pd.Series:
    cleaned = series.astype("string").str.replace(r"\s+", " ", regex=True).str.strip()
    return cleaned.mask(cleaned.eq(""), pd.NA)


def _clean_org_numbers(series: pd.Series) -> pd.Series:
    values = series.astype("string").str.strip().str.replace(r"\.0$", "", regex=True)
    return values.str.replace(r"\D", "", regex=True).str.zfill(9)


def _clean_dates(series: pd.Series) -> pd.Series:
    # Brreg uses ISO dates. Extracting the date avoids locale-dependent parsing.
    return series.astype("string").str.extract(r"(\d{4}-\d{2}-\d{2})", expand=False)


def _parse_booleans(series: pd.Series) -> pd.Series:
    normalized = series.astype("string").str.strip().str.lower()
    result = pd.Series(pd.NA, index=series.index, dtype="Int64")
    result.loc[normalized.isin(TRUE_VALUES)] = 1
    result.loc[normalized.isin(FALSE_VALUES)] = 0
    return result


def _compose_address(frame: pd.DataFrame, target: str) -> pd.Series:
    street_aliases, postcode_aliases, city_aliases = ADDRESS_PARTS[target]
    street = _clean_text(_first_existing(frame, street_aliases)).fillna("")
    postcode = _clean_text(_first_existing(frame, postcode_aliases)).fillna("")
    city = _clean_text(_first_existing(frame, city_aliases)).fillna("")
    postal_line = (postcode + " " + city).str.strip()
    combined = street.copy()
    both = street.ne("") & postal_line.ne("")
    combined.loc[both] = street.loc[both] + ", " + postal_line.loc[both]
    combined.loc[street.eq("")] = postal_line.loc[street.eq("")]
    return combined.mask(combined.eq(""), pd.NA).astype("string")


def clean_company_chunk(raw_frame: pd.DataFrame, imported_at: str | None = None) -> pd.DataFrame:
    """Map one raw CSV chunk into the stable internal company schema."""

    frame = raw_frame.copy()
    frame.columns = normalized_headers(frame.columns)
    timestamp = imported_at or utc_now_iso()
    cleaned = pd.DataFrame(index=frame.index)

    cleaned["org_number"] = _clean_org_numbers(_first_existing(frame, COLUMN_ALIASES["org_number"]))
    cleaned["name"] = _clean_text(_first_existing(frame, COLUMN_ALIASES["name"]))

    text_columns = (
        "org_form_code",
        "org_form_description",
        "municipality",
        "municipality_number",
        "county",
        "county_number",
        "nace_code",
        "nace_description",
        "website",
    )
    for column in text_columns:
        cleaned[column] = _clean_text(_first_existing(frame, COLUMN_ALIASES[column]))

    derived_county_number = cleaned["municipality_number"].astype("string").str[:2]
    cleaned["county_number"] = cleaned["county_number"].fillna(derived_county_number)
    cleaned["county"] = cleaned["county"].fillna(
        cleaned["county_number"].map(COUNTY_NAMES).astype("string")
    )

    cleaned["registered_date"] = _clean_dates(
        _first_existing(frame, COLUMN_ALIASES["registered_date"])
    )
    for column in (
        "is_vat_registered",
        "is_employer",
        "is_bankrupt",
        "is_under_liquidation",
        "is_under_forced_liquidation",
    ):
        cleaned[column] = _parse_booleans(_first_existing(frame, COLUMN_ALIASES[column]))

    cleaned["postal_address"] = _compose_address(frame, "postal_address")
    cleaned["business_address"] = _compose_address(frame, "business_address")
    cleaned["last_updated_at"] = timestamp

    valid = cleaned["org_number"].str.fullmatch(r"\d{9}", na=False) & cleaned["name"].notna()
    dropped = int((~valid).sum())
    if dropped:
        LOGGER.warning("Dropped %s rows without a valid organisation number and name.", dropped)

    return cleaned.loc[valid, list(COMPANY_COLUMNS)].reset_index(drop=True)


def _is_gzip(path: Path) -> bool:
    with path.open("rb") as source:
        return source.read(2) == GZIP_MAGIC


def _open_csv_text(path: Path):
    if _is_gzip(path):
        return gzip.open(path, mode="rt", encoding="utf-8-sig", newline="")
    return path.open(mode="rt", encoding="utf-8-sig", newline="")


def inspect_csv(path: str | Path) -> tuple[list[str], str]:
    """Read the real header, log it, and detect the separator."""

    csv_path = Path(path)
    if not csv_path.exists():
        raise FileNotFoundError(f"CSV file not found: {csv_path}")

    with _open_csv_text(csv_path) as source:
        sample = source.read(131_072)

    try:
        delimiter = csv.Sniffer().sniff(sample, delimiters=";,\t").delimiter
    except csv.Error:
        delimiter = ";"

    with _open_csv_text(csv_path) as source:
        header = next(csv.reader(source, delimiter=delimiter, quotechar='"'))

    LOGGER.info("Detected delimiter: %r", delimiter)
    LOGGER.info("Available CSV columns (%s): %s", len(header), header)
    return header, delimiter


def iter_clean_chunks(
    path: str | Path,
    delimiter: str,
    imported_at: str,
    chunk_size: int = 25_000,
) -> Iterator[pd.DataFrame]:
    """Yield cleaned frames without loading the full Brreg inventory into memory."""

    csv_path = Path(path)
    with _open_csv_text(csv_path) as source:
        chunks = pd.read_csv(
            source,
            sep=delimiter,
            dtype="string",
            keep_default_na=False,
            chunksize=chunk_size,
            quotechar='"',
            doublequote=True,
            on_bad_lines="warn",
        )
        for chunk_number, raw_chunk in enumerate(chunks, start=1):
            cleaned = clean_company_chunk(raw_chunk, imported_at)
            LOGGER.info("Cleaned chunk %s (%s valid rows).", chunk_number, len(cleaned))
            yield cleaned


def download_csv(
    output_path: str | Path = DEFAULT_CSV_PATH,
    url: str = BRREG_CSV_URL,
) -> Path:
    """Stream the full Brreg inventory to disk; never fetch it during app searches."""

    destination = Path(output_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = destination.with_suffix(destination.suffix + ".part")

    LOGGER.info("Downloading Brreg inventory from %s", url)
    try:
        with requests.get(
            url,
            stream=True,
            timeout=(15, 300),
            headers={"User-Agent": "norwegian-pe-deal-screener/0.1"},
        ) as response:
            response.raise_for_status()
            response.raw.decode_content = False
            with temporary_path.open("wb") as output:
                shutil.copyfileobj(response.raw, output, length=1024 * 1024)
        temporary_path.replace(destination)
    except Exception:
        temporary_path.unlink(missing_ok=True)
        raise

    LOGGER.info("Saved %s (%.1f MB).", destination, destination.stat().st_size / 1_000_000)
    return destination


def import_csv(
    csv_path: str | Path,
    db_path: str | Path = DATABASE_PATH,
    chunk_size: int = 25_000,
) -> int:
    """Inspect and fully replace the local company inventory."""

    _, delimiter = inspect_csv(csv_path)
    imported_at = utc_now_iso()
    chunks = iter_clean_chunks(csv_path, delimiter, imported_at, chunk_size)
    count = replace_companies(chunks, imported_at, db_path)
    LOGGER.info("Imported %s companies into %s", f"{count:,}", db_path)
    return count


def _find_raw_column(header: Sequence[str], aliases: Sequence[str]) -> str | None:
    normalized_to_raw = {normalize_column_name(column): column for column in header}
    return next(
        (normalized_to_raw[alias] for alias in aliases if alias in normalized_to_raw),
        None,
    )


def backfill_operational_flags(
    csv_path: str | Path,
    db_path: str | Path = DATABASE_PATH,
    chunk_size: int = 50_000,
) -> int:
    """Backfill VAT and employee signals without replacing imported companies.

    This is useful for databases imported by an older column mapping. Company
    rows, profile fields, and import freshness metadata remain intact.
    """

    header, delimiter = inspect_csv(csv_path)
    org_column = _find_raw_column(header, COLUMN_ALIASES["org_number"])
    vat_column = _find_raw_column(header, COLUMN_ALIASES["is_vat_registered"])
    employer_column = _find_raw_column(header, COLUMN_ALIASES["is_employer"])
    if org_column is None:
        raise ValueError("Could not find the organisation-number column in the CSV.")
    if vat_column is None and employer_column is None:
        raise ValueError("The CSV contains neither VAT nor employee signal columns.")

    selected_columns = [
        column for column in (org_column, vat_column, employer_column) if column is not None
    ]
    initialize_database(db_path)
    staged_rows = 0

    with connect(db_path) as connection:
        connection.execute("DROP TABLE IF EXISTS company_flags_import")
        connection.execute(
            """
            CREATE TABLE company_flags_import (
                org_number TEXT PRIMARY KEY,
                is_vat_registered INTEGER,
                is_employer INTEGER
            ) WITHOUT ROWID
            """
        )
        connection.commit()

        try:
            with _open_csv_text(Path(csv_path)) as source:
                chunks = pd.read_csv(
                    source,
                    sep=delimiter,
                    usecols=selected_columns,
                    dtype="string",
                    keep_default_na=False,
                    chunksize=chunk_size,
                    quotechar='"',
                    doublequote=True,
                    on_bad_lines="warn",
                )
                for chunk_number, raw_chunk in enumerate(chunks, start=1):
                    frame = raw_chunk.copy()
                    frame.columns = normalized_headers(frame.columns)
                    flags = pd.DataFrame(index=frame.index)
                    flags["org_number"] = _clean_org_numbers(
                        _first_existing(frame, COLUMN_ALIASES["org_number"])
                    )
                    flags["is_vat_registered"] = _parse_booleans(
                        _first_existing(frame, COLUMN_ALIASES["is_vat_registered"])
                    )
                    flags["is_employer"] = _parse_booleans(
                        _first_existing(frame, COLUMN_ALIASES["is_employer"])
                    )
                    flags = flags.loc[
                        flags["org_number"].str.fullmatch(r"\d{9}", na=False)
                    ]
                    flags.to_sql(
                        "company_flags_import",
                        connection,
                        if_exists="append",
                        index=False,
                        method="multi",
                        chunksize=500,
                    )
                    staged_rows += len(flags)
                    LOGGER.info(
                        "Staged operational flags chunk %s (%s rows).",
                        chunk_number,
                        len(flags),
                    )
            connection.commit()

            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """
                UPDATE companies AS company
                SET
                    is_vat_registered = COALESCE(
                        flags.is_vat_registered, company.is_vat_registered
                    ),
                    is_employer = COALESCE(flags.is_employer, company.is_employer)
                FROM company_flags_import AS flags
                WHERE company.org_number = flags.org_number
                """
            )
            updated_rows = connection.execute("SELECT changes()").fetchone()[0]
            connection.execute(
                """
                INSERT INTO metadata(key, value) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                ("operational_flags_backfilled_at", utc_now_iso()),
            )
            connection.execute("ANALYZE")
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.execute("DROP TABLE IF EXISTS company_flags_import")
            connection.commit()

    LOGGER.info(
        "Backfilled operational signals for %s of %s staged companies.",
        f"{updated_rows:,}",
        f"{staged_rows:,}",
    )
    backfill_derived_counties(db_path)
    return int(updated_rows)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Download and import the Brreg entity inventory into SQLite."
    )
    parser.add_argument(
        "--csv",
        type=Path,
        default=DEFAULT_CSV_PATH,
        help=f"CSV or gzip CSV path (default: {DEFAULT_CSV_PATH})",
    )
    parser.add_argument(
        "--database",
        type=Path,
        default=DATABASE_PATH,
        help=f"SQLite path (default: {DATABASE_PATH})",
    )
    parser.add_argument(
        "--download",
        action="store_true",
        help="Download the full Brreg CSV before importing it.",
    )
    parser.add_argument(
        "--inspect-only",
        action="store_true",
        help="Print detected CSV columns without changing the database.",
    )
    parser.add_argument(
        "--backfill-flags",
        action="store_true",
        help=(
            "Update VAT and registered-employee signals in place without "
            "replacing company data."
        ),
    )
    parser.add_argument(
        "--chunk-size",
        type=int,
        default=25_000,
        help="Rows cleaned per chunk (default: 25000).",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    args = build_parser().parse_args(argv)

    csv_path = download_csv(args.csv) if args.download else args.csv
    if not csv_path.exists():
        raise SystemExit(
            f"CSV file not found: {csv_path}\n"
            "Run with --download or pass an existing file with --csv PATH."
        )

    if args.inspect_only:
        inspect_csv(csv_path)
        return 0

    if args.chunk_size < 1:
        raise SystemExit("--chunk-size must be at least 1")

    if args.backfill_flags:
        backfill_operational_flags(csv_path, args.database, args.chunk_size)
    else:
        import_csv(csv_path, args.database, args.chunk_size)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
