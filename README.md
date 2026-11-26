# AssumptionWatch (EPAM SCDM prototype)

Synthetic data only. Not a validated clinical-trial system.

## Run in VS Code (Windows / macOS / Linux)

1. Install Python 3.10+ and VS Code with the **Python** extension.
2. VS Code: **File > Open Folder** and choose this folder.
3. Open a terminal: **Terminal > New Terminal**.
4. Create and activate a virtual environment:
   - Windows PowerShell: `py -m venv .venv` then `.venv\Scripts\Activate.ps1`
     (if blocked: `Set-ExecutionPolicy -Scope Process Bypass`)
   - macOS/Linux: `python3 -m venv .venv` then `source .venv/bin/activate`
5. Select the interpreter: **Ctrl+Shift+P > Python: Select Interpreter > .venv**.
6. Install packages: `pip install -r requirements.txt`
7. (Optional) Run the tests: `python -m pytest -q` (all should pass).
8. Start the app: `streamlit run app.py` (or press **F5** and pick "AssumptionWatch (Streamlit)").
9. Open http://localhost:8501 if the browser does not open automatically. Stop with **Ctrl+C**.

The workbook is read from `data/EPAM_SCDM_Synthetic_Data.xlsx`. Decisions are saved to `outputs/audit_log.csv`.

## Demo (about 3 minutes)

1. Scenario SC01, role ClinOps. State that the data is synthetic.
2. Move the week slider from 10 to 40: tiles go green, amber, red.
3. Alerts tab: open the Enrollment alert, read deviation, impact and recommendation, then record a decision.
4. Data and audit tab: show the entry and "Chain intact".
5. Role Biostat, open an Event rate alert: only "Notify specialist" is offered.
6. Evaluation tab: report the numbers with their denominators, including the false positives.

## Troubleshooting

| Problem | Fix |
|---|---|
| `streamlit` not recognised | Activate `.venv`, then `pip install -r requirements.txt` |
| Port 8501 busy | `streamlit run app.py --server.port 8502` |
| "Workbook not found" | Put the .xlsx in `data/` or upload it in the sidebar |
| "Audit log integrity check failed" | Data and audit tab > Archive damaged log |
| Import errors | Confirm the terminal is in this folder and the interpreter is `.venv` |

## Files

`app.py` interface · `data_loader.py` load and validate · `aggregation.py` weighted rates · `detector.py` breach rule ·
`evaluation.py` event matching and metrics · `audit.py` policy and hash-chained log · `tests/` acceptance tests.
