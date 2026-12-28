# Mini Clinical Data Platform

Setup:

    pip install -r requirements.txt

Run the pipeline on any folder with the same layout:

    python pipeline.py --data PATH_TO_CSV_FOLDER

Bad input tests:

    python test_bad_inputs.py

Independent check:

    python verify.py PATH_TO_CSV_FOLDER

Query API (then open http://127.0.0.1:5000/research-question):

    python query.py

Design, limits and AI log: REPORT.md

Data: Coherent Data Set, MITRE, CC BY 4.0 (not included).
