# Answer quality evaluation

Run this against a locally running Production LangGraph API. The 20 cases
include 17 short answers scored by exact pattern and 3 answers for manual
review. This is an evaluation of model responses, not a mocked unit test.

From the repository root in PowerShell:

```powershell
python -m uvicorn app.main:app --reload --port 8000
```

In a second PowerShell window:

```powershell
python .\evals\run_answer_quality.py
```

The runner spaces out calls to respect the API's 20/minute rate limit. It
produces a JSON report in `evals/results/`, which Git ignores. It will make
up to 20 real model requests and may incur API charges. If the API responds
with a cached answer, that case is reported as CACHED and excluded from the
score. Restart the API to clear its in-memory cache before a fresh run.

`closed_answer_accuracy` covers only the 17 closed-answer cases. Read each
FAIL and REVIEW response before drawing conclusions; pattern scoring cannot
establish correctness of free-form explanations. Do not run this script in
Render's build or startup commands.
