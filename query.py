"""Aggregate-only queries. API: python query.py   (then open http://127.0.0.1:5000)"""
import math
import duckdb

MIN_COUNT = 10
RESEARCH_QUESTION = dict(diagnosis="44054006", drug="metformin", lab="4548-4", above=5.7,
                         after_drug=True, adult=True)


def count_patients(database, diagnosis=None, drug=None, lab=None, above=None, after_drug=False, adult=False):
    """Return {'count': n}, or a refusal when n is under MIN_COUNT."""
    if not (diagnosis or drug or lab):
        raise ValueError("give at least one of: diagnosis, drug, lab")
    if (after_drug or adult) and not drug:
        raise ValueError("after_drug and adult need a drug")
    if after_drug and not lab:
        raise ValueError("after_drug needs a lab")
    if above is not None and (not lab or not math.isfinite(above)):
        raise ValueError("above needs a lab and a finite number")

    where, params = [], []
    with_clause = ""
    if drug:
        with_clause = """WITH first_drug AS (SELECT pid, min(start_date) AS first_date FROM medications
                         WHERE contains(drug, ?) GROUP BY pid) """
        params.append(drug.strip().lower())
        where.append("p.pid IN (SELECT pid FROM first_drug)")
    if adult:
        where.append("(SELECT first_date FROM first_drug f WHERE f.pid = p.pid) >= p.adult_from")
    if diagnosis:
        where.append("p.pid IN (SELECT pid FROM conditions WHERE code = ?)")
        params.append(diagnosis)
    if lab:
        test = "o.pid = p.pid AND o.code = ?"
        params.append(lab)
        if above is not None:
            test += " AND o.value_num > ?"
            params.append(above)
        if after_drug:
            test += " AND o.obs_date > (SELECT first_date FROM first_drug f WHERE f.pid = p.pid)"
        where.append(f"EXISTS (SELECT 1 FROM observations o WHERE {test})")

    with duckdb.connect(str(database), read_only=True) as db:
        n = db.execute(f"{with_clause}SELECT count(*) FROM patients p WHERE {' AND '.join(where)}", params).fetchone()[0]
    if n < MIN_COUNT:
        return {"refused": f"fewer than {MIN_COUNT} patients match"}
    return {"count": n}


def create_app(database="out/clinical.duckdb"):
    from flask import Flask, jsonify, request
    app = Flask(__name__)

    @app.get("/research-question")
    def research_question():
        return jsonify(count_patients(database, **RESEARCH_QUESTION))

    @app.get("/count")
    def count():
        args = request.args
        allowed = {"diagnosis", "drug", "lab", "above", "after_drug", "adult"}
        try:
            if set(args) - allowed:
                raise ValueError(f"allowed parameters: {sorted(allowed)}")
            above = float(args["above"]) if "above" in args else None
            return jsonify(count_patients(database, args.get("diagnosis"), args.get("drug"), args.get("lab"),
                                          above, args.get("after_drug") == "1", args.get("adult") == "1"))
        except ValueError as error:
            return jsonify(error=str(error)), 400

    return app


if __name__ == "__main__":
    create_app().run()