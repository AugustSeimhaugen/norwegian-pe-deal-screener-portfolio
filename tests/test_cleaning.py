from __future__ import annotations

import gzip

import pandas as pd

from src.database import (
    COMPANY_COLUMNS,
    get_company,
    get_last_imported_at,
    replace_companies,
    search_companies,
)
from src.ingest_brreg import (
    backfill_operational_flags,
    clean_company_chunk,
    import_csv,
    normalize_column_name,
)


def test_normalize_column_name_handles_camel_case_and_norwegian_letters() -> None:
    assert normalize_column_name("næringskode1.beskrivelse") == "naeringskode1_beskrivelse"
    assert normalize_column_name("registrertIMerverdiavgiftsregisteret") == (
        "registrert_i_merverdiavgiftsregisteret"
    )
    assert normalize_column_name("registrertIMvaRegisteret") == (
        "registrert_i_mva_registeret"
    )
    assert normalize_column_name("harRegistrertAntallAnsatte") == (
        "har_registrert_antall_ansatte"
    )


def test_clean_company_chunk_maps_known_brreg_columns() -> None:
    raw = pd.DataFrame(
        {
            "organisasjonsnummer": ["123 456 789", "invalid"],
            "navn": [" Eksempel AS ", ""],
            "organisasjonsform.kode": ["AS", "ENK"],
            "organisasjonsform.beskrivelse": ["Aksjeselskap", "Enkeltpersonforetak"],
            "forretningsadresse.kommune": ["OSLO", "BERGEN"],
            "forretningsadresse.kommunenummer": ["0301", "4601"],
            "forretningsadresse.adresse": ["Storgata 1\n", "Bryggen 1"],
            "forretningsadresse.postnummer": ["0155", "5003"],
            "forretningsadresse.poststed": ["OSLO", "BERGEN"],
            "naeringskode1.kode": ["62.010", ""],
            "naeringskode1.beskrivelse": ["Programmeringstjenester", ""],
            "registreringsdatoEnhetsregisteret": ["2018-05-12", "2020-01-01"],
            "registrertIMvaRegisteret": ["Ja", "Nei"],
            "harRegistrertAntallAnsatte": ["true", "false"],
            "konkurs": ["false", "false"],
        }
    )

    cleaned = clean_company_chunk(raw, imported_at="2026-08-08T10:00:00+00:00")

    assert len(cleaned) == 1
    company = cleaned.iloc[0]
    assert company["org_number"] == "123456789"
    assert company["name"] == "Eksempel AS"
    assert company["org_form_code"] == "AS"
    assert company["municipality_number"] == "0301"
    assert company["nace_code"] == "62.010"
    assert company["registered_date"] == "2018-05-12"
    assert company["is_vat_registered"] == 1
    assert company["is_employer"] == 1
    assert company["business_address"] == "Storgata 1, 0155 OSLO"


def test_import_csv_handles_gzip_and_quoted_multiline_fields(tmp_path) -> None:
    csv_path = tmp_path / "enheter.csv.gz"
    database_path = tmp_path / "companies.sqlite3"
    csv_text = (
        'organisasjonsnummer,navn,organisasjonsform.kode,'
        'forretningsadresse.adresse,forretningsadresse.postnummer,'
        'forretningsadresse.poststed\n'
        '987654321,"EKSEMPEL, INVEST AS",AS,"Karl Johans gate 1\n3. etasje",'
        '0154,OSLO\n'
    )
    with gzip.open(csv_path, "wt", encoding="utf-8", newline="") as output:
        output.write(csv_text)

    count = import_csv(csv_path, database_path, chunk_size=1)

    assert count == 1
    assert get_last_imported_at(database_path) is not None
    company = search_companies("987654321", db_path=database_path).iloc[0]
    assert company["name"] == "EKSEMPEL, INVEST AS"


def test_operational_flag_backfill_preserves_company_data(tmp_path) -> None:
    csv_path = tmp_path / "enheter.csv.gz"
    database_path = tmp_path / "companies.sqlite3"
    row = {column: None for column in COMPANY_COLUMNS}
    row.update(
        {
            "org_number": "987654321",
            "name": "PRESERVED COMPANY AS",
            "org_form_code": "AS",
            "municipality": "OSLO",
            "municipality_number": "0301",
            "last_updated_at": "2026-08-08T10:00:00+00:00",
        }
    )
    replace_companies(
        [pd.DataFrame([row])],
        "2026-08-08T10:00:00+00:00",
        database_path,
    )
    csv_text = (
        "organisasjonsnummer,registrertIMvaRegisteret,"
        "harRegistrertAntallAnsatte\n"
        "987654321,true,true\n"
    )
    with gzip.open(csv_path, "wt", encoding="utf-8", newline="") as output:
        output.write(csv_text)

    updated = backfill_operational_flags(csv_path, database_path, chunk_size=1)

    assert updated == 1
    company = get_company("987654321", database_path)
    assert company is not None
    assert company["name"] == "PRESERVED COMPANY AS"
    assert company["is_vat_registered"] == 1
    assert company["is_employer"] == 1
    assert company["county"] == "Oslo"
    assert company["last_updated_at"] == "2026-08-08T10:00:00+00:00"
