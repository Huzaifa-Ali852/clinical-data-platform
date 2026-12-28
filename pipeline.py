"""Raw CSVs -> one clean, private DuckDB file.  Usage: python pipeline.py --data FOLDER"""
import argparse, hashlib, hmac, re, secrets
from pathlib import Path
import duckdb
from query import count_patients, RESEARCH_QUESTION

# (LOINC code, unit found) -> (canonical unit, SQL conversion of v)
CONVERSIONS = {
    ("4548-4", "mmol/mol"): ("%", "v / 10.929 + 2.15"),
    ("2339-0", "mmol/L"): ("mg/dL", "v * 18.016"),
    ("29463-7", "[lb_av]"): ("kg", "v * 0.45359237"),
    ("8302-2", "[in_i]"): ("cm", "v * 2.54"),
    ("1742-6", "[iU]/L"): ("U/L", "v"),
    ("1920-8", "[iU]/L"): ("U/L", "v"),
    ("6768-6", "[iU]/L"): ("U/L", "v"),
    ("33914-3", "mL/min"): ("mL/min/{1.73_m2}", "v"),
}
FIXED_UNITS = {"4548-4": "%"}


def generic_name(description):
    """'24 HR Metformin hydrochloride 500 MG ... [Brand]' -> 'metformin'."""
    text = re.sub(r"\[.*?\]|[{}()]", " ", (description or "").lower())
    names = set()
    for part in text.split(" / "):
        part = re.sub(r"^\s*(\d+(\.\d+)?\s*(hr|ml|actuat|day)\s+)+", "", part.strip())
        part = re.split(r"\s+\d", part)[0]
        part = re.sub(r"\b(hydrochloride|oral|tablet|capsule|injection|solution)\b", "", part)
        part = " ".join(part.split())
        if part:
            names.add(part)
    return " / ".join(sorted(names))


def keyed_hash(key, text):
    return hmac.new(key, text.encode(), hashlib.sha256).hexdigest()


def load_key(out):
    path = out / "secret.key"
    if not path.exists():
        path.write_bytes(secrets.token_bytes(32))
    return path.read_bytes()


def remove(db, table, condition, reason):
    """Log matching rows (row number only, never identifiers), then delete them."""
    db.execute(f"INSERT INTO audit SELECT '{table}', row_no, 'rejected', ? FROM {table} WHERE {condition}", [reason])
    db.execute(f"DELETE FROM {table} WHERE {condition}")


def fix(db, table, condition, reason, assignment):
    db.execute(f"INSERT INTO audit SELECT '{table}', row_no, 'fixed', ? FROM {table} WHERE {condition}", [reason])
    db.execute(f"UPDATE {table} SET {assignment} WHERE {condition}")


def day(column):
    """Calendar date exactly as written (no timezone conversion)."""
    return f"TRY_CAST(substr({column}, 1, 10) AS DATE)"


def load(db, folder, table):
    path = (folder / f"{table}.csv").as_posix().replace("'", "''")
    db.execute(f"""CREATE TABLE {table} AS SELECT row_number() OVER () AS row_no, *
                   FROM read_csv('{path}', header=true, all_varchar=true)""")
    columns = [c[0] for c in db.execute(f"DESCRIBE {table}").fetchall() if c[0] != "row_no"]
    db.execute(f"UPDATE {table} SET " + ", ".join(f'"{c}" = nullif(trim("{c}"), \'\')' for c in columns))
    group = ", ".join(f'"{c}"' for c in columns)
    remove(db, table, f"""row_no IN (SELECT row_no FROM (SELECT row_no, row_number() OVER
                  (PARTITION BY {group} ORDER BY row_no) AS n FROM {table}) WHERE n > 1)""", "exact duplicate row")


def clean_patients(db):
    remove(db, "patients", "Id IS NULL", "missing patient id")
    remove(db, "patients", "row_no NOT IN (SELECT min(row_no) FROM patients GROUP BY Id)", "repeated patient id")
    remove(db, "patients", f"{day('BIRTHDATE')} IS NULL OR {day('BIRTHDATE')} > current_date", "invalid birth date")
    fix(db, "patients", f"DEATHDATE IS NOT NULL AND ({day('DEATHDATE')} IS NULL OR {day('DEATHDATE')} < {day('BIRTHDATE')})",
        "invalid death date blanked", "DEATHDATE = NULL")


def clean_events(db, table, date_column):
    remove(db, table, "PATIENT IS NULL OR PATIENT NOT IN (SELECT Id FROM patients)", "unknown patient")
    remove(db, table, "CODE IS NULL", "missing code")
    remove(db, table, f"{day(date_column)} IS NULL OR {day(date_column)} > current_date", "invalid or future date")
    remove(db, table, f"""{day(date_column)} < (SELECT {day('BIRTHDATE')} FROM patients p
                          WHERE p.Id = {table}.PATIENT)""", "date before birth")
    if table != "observations":
        fix(db, table, f"STOP IS NOT NULL AND ({day('STOP')} IS NULL OR {day('STOP')} < {day('START')})",
            "invalid stop date blanked", "STOP = NULL")


def clean_observations(db):
    remove(db, "observations", "VALUE IS NULL", "blank value")
    for (code, unit), (target, formula) in CONVERSIONS.items():
        new_value = formula.replace("v", "TRY_CAST(VALUE AS DOUBLE)")
        fix(db, "observations", f"CODE = '{code}' AND UNITS = '{unit}' AND TRY_CAST(VALUE AS DOUBLE) IS NOT NULL",
            f"converted {unit} to {target}", f"VALUE = CAST({new_value} AS VARCHAR), UNITS = '{target}'")
    remove(db, "observations", "TYPE = 'numeric' AND TRY_CAST(VALUE AS DOUBLE) IS NULL", "non-numeric value")
    db.execute("""CREATE TABLE units AS SELECT CODE, mode(UNITS) AS unit FROM observations
                  WHERE TYPE = 'numeric' AND UNITS IS NOT NULL GROUP BY CODE""")
    for code, unit in FIXED_UNITS.items():
        db.execute("DELETE FROM units WHERE CODE = ?", [code])
        db.execute("INSERT INTO units VALUES (?, ?)", [code, unit])
    remove(db, "observations", """CODE IN (SELECT CODE FROM units) AND UNITS IS DISTINCT FROM
              (SELECT unit FROM units u WHERE u.CODE = observations.CODE)""", "wrong or missing unit")
    remove(db, "observations", "CODE = '4548-4' AND NOT coalesce(TRY_CAST(VALUE AS DOUBLE) BETWEEN 2 AND 25, false)",
           "implausible HbA1c")


def pseudonymise(db, key):
    """Stable made-up id and a per-patient date shift of -365..365 days (never 0)."""
    db.execute("CREATE TABLE ids (Id VARCHAR, pid VARCHAR, shift INTEGER)")
    rows = []
    for (real,) in db.execute("SELECT Id FROM patients").fetchall():
        number = int(keyed_hash(key, "shift:" + real), 16) % 730 - 365
        rows.append((real, "P" + keyed_hash(key, "id:" + real)[:16], number if number < 0 else number + 1))
    db.executemany("INSERT INTO ids VALUES (?, ?, ?)", rows)


def publish(db, database):
    """Copy only allow-listed columns into the output file."""
    database.unlink(missing_ok=True)
    db.execute(f"ATTACH '{database.as_posix()}' AS clean")
    # adult_from is shifted with everything else, so "18 or over" survives leap years.
    db.execute(f"""CREATE TABLE clean.patients AS SELECT pid,
        {day('BIRTHDATE')} + shift AS birth_date,
        CAST({day('BIRTHDATE')} + INTERVAL 18 YEAR AS DATE) + shift AS adult_from,
        {day('DEATHDATE')} + shift AS death_date, GENDER AS gender, RACE AS race, ETHNICITY AS ethnicity
        FROM patients JOIN ids USING (Id)""")
    db.execute(f"""CREATE TABLE clean.conditions AS SELECT pid, {day('START')} + shift AS start_date,
        {day('STOP')} + shift AS stop_date, CODE AS code, DESCRIPTION AS description
        FROM conditions JOIN ids ON PATIENT = Id""")
    db.execute("CREATE TABLE drugs (DESCRIPTION VARCHAR, generic VARCHAR)")
    names = db.execute("SELECT DISTINCT DESCRIPTION FROM medications WHERE DESCRIPTION IS NOT NULL").fetchall()
    if names:
        db.executemany("INSERT INTO drugs VALUES (?, ?)", [(d, generic_name(d)) for (d,) in names])
    db.execute(f"""CREATE TABLE clean.medications AS SELECT pid, {day('START')} + shift AS start_date,
        {day('STOP')} + shift AS stop_date, CODE AS code, generic AS drug
        FROM medications JOIN ids ON PATIENT = Id LEFT JOIN drugs USING (DESCRIPTION)""")
    db.execute(f"""CREATE TABLE clean.observations AS SELECT pid, {day('DATE')} + shift AS obs_date,
        CODE AS code, DESCRIPTION AS description, TRY_CAST(VALUE AS DOUBLE) AS value_num,
        CASE WHEN TRY_CAST(VALUE AS DOUBLE) IS NULL THEN VALUE END AS value_text, UNITS AS unit
        FROM observations JOIN ids ON PATIENT = Id""")


def run(folder, out):
    out.mkdir(parents=True, exist_ok=True)
    db = duckdb.connect()
    db.execute("CREATE TABLE audit (source VARCHAR, row_no BIGINT, action VARCHAR, reason VARCHAR)")
    for table in ["patients", "conditions", "medications", "observations"]:
        print(f"Loading {table}...")
        load(db, folder, table)
    print("Cleaning...")
    clean_patients(db)
    clean_events(db, "conditions", "START")
    clean_events(db, "medications", "START")
    clean_events(db, "observations", "DATE")
    clean_observations(db)
    pseudonymise(db, load_key(out))
    publish(db, out / "clinical.duckdb")
    db.execute(f"COPY audit TO '{(out / 'audit_log.csv').as_posix()}' (HEADER)")
    summary = db.execute("SELECT source, action, reason, count(*) FROM audit GROUP BY ALL ORDER BY ALL").fetchall()
    lines = [f"{s} | {a} | {r} | {n}" for s, a, r, n in summary]
    (out / "summary.txt").write_text("\n".join(lines) + "\n")
    print("\n".join(lines) or "No rows rejected or fixed.")
    db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", required=True, type=Path)
    parser.add_argument("--out", default=Path("out"), type=Path)
    args = parser.parse_args()
    run(args.data, args.out)
    print("\nResearch question answer:", count_patients(args.out / "clinical.duckdb", **RESEARCH_QUESTION))