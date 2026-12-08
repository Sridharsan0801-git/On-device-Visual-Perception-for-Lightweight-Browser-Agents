# SIH26171 · Privacy-Preserving On-Device Visual Perception

Fieldwork is a local browser agent and inspection dashboard. Browser screenshots, OCR, contours, raw control values, and action grounding stay on the device. Only an allowlisted `SafeAgentContext` can be sent to the optional server-configured LLM planner; the deterministic planner is the default and makes no external calls.

## Privacy Boundaries

```text
Local boundary
  Browser page -> screenshot -> OpenCV + local OCR -> PII masking -> safe context
       |                |                |                   |
       +-- local DOM control summary ----+                   +--> masked preview
                                                             |
Outbound boundary                                           v
  strict Pydantic allowlist -> deterministic planner OR configured text-only LLM
  (no screenshot, raw DOM, raw coordinates, raw PII, or environment secrets)
```

The dashboard's masked screenshot is produced locally before it is sent over the local API to the browser UI. The planner receives only the frozen, coordinate-free `SafeAgentContext`. The controller binds each `visual_N` decision to one observation and resolves its local center point immediately before guarded Playwright execution. Password/OTP fields cause `PAUSED_AUTH`; credentials are never entered by the agent.

## Requirements

- Python 3.10+ and Node.js 20+
- Windows, macOS, or Linux; Chromium, Chrome, or Edge
- On Python 3.10–3.12 the default OCR dependency is `rapidocr-onnxruntime`. Python 3.13+ uses the `rapidocr` distribution and ONNX Runtime due upstream wheel availability. Tesseract via `pytesseract` is optional; OpenCV-only perception remains available as a fallback.

## Windows Setup

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r backend\requirements-dev.txt
python -m playwright install chromium
To install the optional Tesseract adapter, use `python -m pip install -r backend\requirements-optional.txt` and install the Tesseract executable separately. `OCR_BACKEND=tesseract` selects it; `OCR_BACKEND=opencv` selects contours-only fallback.
Set-Location frontend
npm install
Set-Location ..
```

For Python 3.14, create the environment with `py -3.14`; the requirements select the compatible RapidOCR package. No `.env` file is needed for deterministic mode.

Start the services in two PowerShell terminals:

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --reload
```

```powershell
Set-Location frontend
npm run dev
```

Then open `http://127.0.0.1:5173`. The helper `scripts\dev.ps1` launches both services when a project `.venv` is present. The API docs are at `http://127.0.0.1:8000/docs`.

To enable an OpenAI-compatible planner, set `LLM_BASE_URL`, `LLM_MODEL`, and optionally `LLM_API_KEY` in the server process environment. They are never exposed to Vite or logged. LLM mode fails visibly if unavailable or invalid; it never falls back silently.

## Tests and Benchmark

```powershell
python -m pytest backend\tests -q
python benchmarks\run_benchmark.py
```

The benchmark writes `benchmarks/results/latest.json` and `latest.md`. Its schema is `BenchmarkResult` in `backend/app/models.py`, shared with `frontend/src/types/index.ts` and the dashboard's Benchmarks view. OCR milliseconds are measured on the local synthetic fixture; PII scores use the labeled fixture strings.

## Research Add-On

Runs default to `LOCAL_ONLY=true`, which blocks sanitized LLM planner requests. To explicitly enable the optional planner ablation, set `LOCAL_ONLY=false`, `LLM_BASE_URL`, and `LLM_MODEL` in the backend process; requests contain only the validated, geometry-free `SafeAgentContext`. `GET /api/privacy/self-test` runs the synthetic canary check.

Select a run profile with `PERCEPTION_PROFILE=fast_cpu|balanced_cpu|high_accuracy_cpu|auto_adaptive`. Auto-adaptive mode measures the three local CPU profiles and chooses the fastest candidate meeting `ACCURACY_BUDGET` and `LATENCY_BUDGET_MS` (defaults `0.85` and `800`). Its candidate-retention value is a local proxy, not DOM-ground-truth accuracy.

Run the evaluation harness with `python benchmarks/adaptive_bench.py`. It benchmarks all three profiles on the local travel form and the public Expand Testing and Herokuapp table sandboxes, extracts DOM boxes locally for evaluation only, and writes measured JSON/Markdown to `benchmarks/results/adaptive_latest.*`. Use `--skip-public` for offline fixture-only runs. The dashboard loads this adaptive result when present and exposes CSV, Markdown, and LaTeX profile-table exports.

## Controls and Limits

- Maximum 10 action steps per run; each action consumes one observation binding.
- Pause/resume/stop are available from the dashboard. Stop cancels before the next action and during a paused loop.
- After each action, the controller waits `SETTLE_MS` (default 750), recaptures and re-masks, and checks local OCR/URL state without another planner call.
- Demo pages are served locally at `/demos/travel_form.html`, `/demos/auth_mock.html`, and `/demos/search_mock.html`.
