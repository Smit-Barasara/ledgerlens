# LedgerLens Evaluation

## Reported status

The project includes synthetic invoice generation and scoring, but this repository does
not claim an accuracy or latency result until a real evaluation run is completed.

## Run a baseline

```powershell
cd backend
python -m evals.run --mode regex
```

Reports are written under `evals/reports/`.

Paid model runs require both `--allow-paid` and `ANTHROPIC_API_KEY`. Synthetic results
do not establish real-world invoice accuracy.

## Load test

```powershell
k6 run load/k6.js
```

The load test is a performance probe, not evidence of production capacity.
