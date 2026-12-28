"""Builds a tiny made-up folder with bad inputs and shows how the pipeline responds."""
import csv, tempfile
from pathlib import Path
import duckdb
from pipeline import run
from query import count_patients, RESEARCH_QUESTION


def write(folder, name, header, rows):
    with open(folder / f"{name}.csv", "w", newline="") as file:
        csv.writer(file).writerows([header] + rows)


with tempfile.TemporaryDirectory() as tmp:
    data, out = Path(tmp) / "data", Path(tmp) / "out"
    data.mkdir()
    ids = [f"test-{i}" for i in range(12)]
    write(data, "patients", ["Id", "BIRTHDATE", "DEATHDATE", "GENDER", "RACE", "ETHNICITY"],
          [[i, "1980-02-29", "", "F", "x", "y"] for i in ids])
    write(data, "conditions", ["START", "STOP", "PATIENT", "CODE", "DESCRIPTION"],
          [["2010-01-01", "", i, "44054006", "Diabetes"] for i in ids]
          + [["2010-01-01", "", ids[0], "999", "Rare disease"]])
    drug = "24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet"
    write(data, "medications", ["START", "STOP", "PATIENT", "CODE", "DESCRIPTION"],
          [["2015-01-01T10:00:00Z", "", i, "860975", drug] for i in ids])
    good = [["2016-01-01T10:00:00Z", i, "4548-4", "HbA1c", "6.5", "%", "numeric"] for i in ids]
    bad = [
        ["2016-02-01", ids[0], "4548-4", "HbA1c", "48", "mmol/mol", "numeric"],  # convertible unit
        ["2016-02-01", ids[0], "4548-4", "HbA1c", "120", "mg/dL", "numeric"],    # wrong unit
        ["2016-02-30", ids[0], "4548-4", "HbA1c", "7.0", "%", "numeric"],        # impossible date
        ["2016-02-01", "nobody", "4548-4", "HbA1c", "7.0", "%", "numeric"],      # unknown patient
        good[0],                                                                # repeated row
    ]
    write(data, "observations", ["DATE", "PATIENT", "CODE", "DESCRIPTION", "VALUE", "UNITS", "TYPE"], good + bad)

    run(data, out)
    database = out / "clinical.duckdb"
    answer = count_patients(database, **RESEARCH_QUESTION)
    single = count_patients(database, diagnosis="999")
    print("\nResearch question:", answer)
    print("Query singling out one patient:", single)
    assert answer == {"count": 12} and "refused" in single
    with duckdb.connect(str(database), read_only=True) as db:
        assert db.execute("SELECT count(*) FROM patients WHERE pid LIKE 'test-%'").fetchone()[0] == 0
    print("All bad-input tests passed.")