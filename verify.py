"""Independent check: answer from the raw CSVs must match the clean dataset."""
import sys
from pathlib import Path
import duckdb
from query import count_patients, RESEARCH_QUESTION

folder = Path(sys.argv[1]).as_posix()
def raw(name):
    return f"read_csv('{folder}/{name}.csv', all_varchar=true)"

n = duckdb.sql(f"""
WITH m AS (SELECT PATIENT, min(CAST(substr(START,1,10) AS DATE)) AS first FROM {raw('medications')}
           WHERE lower(DESCRIPTION) LIKE '%metformin%' GROUP BY PATIENT)
SELECT count(*) FROM m JOIN {raw('patients')} p ON p.Id = m.PATIENT
WHERE CAST(p.BIRTHDATE AS DATE) + INTERVAL 18 YEAR <= m.first
  AND m.PATIENT IN (SELECT PATIENT FROM {raw('conditions')} WHERE CODE='44054006')
  AND m.PATIENT IN (SELECT o.PATIENT FROM {raw('observations')} o JOIN m x ON o.PATIENT=x.PATIENT
      WHERE o.CODE='4548-4' AND CAST(o.VALUE AS DOUBLE) > 5.7 AND CAST(substr(o.DATE,1,10) AS DATE) > x.first)
""").fetchall()[0][0]
clean = count_patients("out/clinical.duckdb", **RESEARCH_QUESTION).get("count")
print("raw:", n, "| clean:", clean, "|", "MATCH" if n == clean else "MISMATCH")