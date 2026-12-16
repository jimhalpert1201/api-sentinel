# API Sentinel Load Testing

Isolated [Locust](https://locust.io/) load-testing harness kept separate from runtime/backend dependencies to avoid `gevent` conflicts with `pytest` and keep production containers minimal.

## Setup

```bash
python -m venv .venv-load
source .venv-load/bin/activate  # or .venv-load\Scripts\activate on Windows
pip install -r tests/load/requirements-load.txt
```

## Headless Smoke Load Run

```bash
locust -f tests/load/locustfile.py \
  --headless \
  --host http://127.0.0.1:8000 \
  --users 20 \
  --spawn-rate 5 \
  --run-time 60s
```

Optional environment variables:

- `LOAD_TEST_USERNAME` — Reuse an existing account instead of registering per simulated user.
- `LOAD_TEST_PASSWORD` — Password for `LOAD_TEST_USERNAME`.
