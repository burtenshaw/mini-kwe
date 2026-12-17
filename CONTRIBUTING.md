# Contributing

[AGENTS.md](AGENTS.md) sets the code style, the test style and the commit message format.

Install the `full` extra for development. The `dev` extra lacks `modal` and
`contree-sdk`, which some test modules import.

```bash
uv venv --python 3.13
source .venv/bin/activate
uv pip install -e ".[full]"
pre-commit install
pytest
```

Most browser tests skip on a local machine. They run fully only in the browser
job on Hugging Face Jobs, `python cloud/browser_jobs.py check`, after the build
steps in the [browser study](docs/browser-study.md#run-through-hf-jobs).

`src/minisweagent` is an unchanged copy of mini-SWE-agent. Report issues in that
code upstream at [SWE-agent/mini-swe-agent](https://github.com/SWE-agent/mini-swe-agent/issues).
