# SpendLens AI — Browser workspace

This is an additive frontend experiment. It reuses the business-logic functions in the existing root `app.py`, plus `src/batch.py`, `src/analytics.py`, `src/expense_qa.py`, `src/schemas.py`, `src/validation.py`, `src/duplicates.py` and `src/currency.py`. It does not replace these files, the Streamlit UI, or the API key. The browser frontend uses native HTML, CSS and JavaScript; FastAPI exposes Python operations to it over HTTP. No Node/npm or CDN is required.

## Windows local installation

1. Stop any running Streamlit process with Ctrl+C. Extract this archive into the existing `Spendlens-AI` project root, not into `src`.
2. Activate the existing environment with `.venv\Scripts\activate.bat`.
3. `python -m pip install -r requirements-workspace.txt`
4. `python -m pip check`
5. `python -m pytest tests/test_workspace.py -v`
6. `python -m uvicorn workspace:api --host 127.0.0.1 --port 8000`
7. Open `http://127.0.0.1:8000/` in your browser. Do not expose this local prototype to the internet yet.

Click **Explore sample workspace** to load the five synthetic test receipts. Three are pre-approved and included; expected net spending INR 2,205.00, Transport 1,260.00, Food & Beverages 945.00. The sample uses ground-truth values rather than live AI extraction; sample data is labelled. Actual uploads and natural-language Q&A still use Gemini and require consent. Historical conversion calls the existing currency module. Verify the live paths separately. All sample receipt dates fall in the same week, so one weekly bar is expected.

To go back to Streamlit, stop Uvicorn and run `python -m streamlit run app.py`. Your old UI and backend remain unchanged.

## Tests and limitations

10 API regression tests passed in the development environment using the prior supplied application, compatible reconstructed schema/validation/duplicate modules, a simulated Gemini extractor and question planner, and simulated same-currency conversion. The existing app and batch/analytics/Q&A sources were reused. An offline Chromium rendering with an injected sample API response displayed the overview, reports and assistant pages; at a 390px viewport there was no horizontal overflow. Direct browser navigation was blocked by the testing environment. Live end-to-end browser/API communication, live Gemini and foreign FX still require local testing.

Sessions are isolated by an opaque HttpOnly cookie, kept in process memory and replaced on new upload. The service is intended to run locally with one worker; records disappear on restart, or after expiry (lazy cleanup). Export before clearing. No accounts or durable storage, no production rate limiter, no deployment configuration, no public hosting security review. The file limits are inherited from the existing product. For a public deployment, add request size enforcement at the hosting edge, quotas/rate limits, robust session expiry, cloud secret support, and review concurrent access/resource consumption. Do not submit or expose a private API key. The existing Streamlit deployment remains an alternative. Review warnings, currency confirmation, duplicate exclusion and exact Decimal report calculations reuse the existing business logic.

## New files

- `workspace.py`: HTTP API adapter and session management.
- `webui/index.html`: page layout and native dialogs.
- `webui/style.css`: brand theme, responsive layout and reduced-motion-aware animations.
- `webui/main.js`: browser events, API calls, rendering and chart geometry (not financial calculations).
- `webui/samples/`: fictional receipt fixtures, not real transactions.
- `tests/test_workspace.py`: offline integration regression tests.
- `requirements-workspace.txt`: additional Python packages.

AI-assisted code and synthetic fixture generation should be disclosed in the project README. Keep the old Streamlit version as a fallback until this version passes real end-to-end testing.
