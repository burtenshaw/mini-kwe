<img src="assets/icon.svg" width="64" height="64" alt="">

# mini-kwe

Give the agent a folder of references and a task. It can look up evidence, run
read-only SQL over tables, save deliverables, and reopen them for review.
The command returns the files, an answer, and a private record of the tool calls.

This is a fork of [mini-SWE-agent 2.4.6](https://github.com/SWE-agent/mini-swe-agent/tree/04d809ceab9df28f9adaed044884180159172930).
It keeps the upstream loop, limits and trajectory writer. The knowledge-work
entry point replaces the shell with task-specific tools. mini-kwe, including the
vendored copy of mini-SWE-agent (kept unchanged in `src/minisweagent`), is
released under the [MIT license](LICENSE.md).

[Research and design](docs/knowledge-review.md) · [Evaluations and results](docs/evaluation.md) · [Model settings](results/harness.md) · [WebArena-Verified](docs/webarena.md)

## Run an office task

Use Python 3.13, Bash, and a Hugging Face account with Jobs, bucket and
Inference Providers access. HF bills CPU time and tokens. Use a private bucket
that only you can write to. The input folder and trace may contain sensitive
information. The agent sends task text and tool observations to the model provider.

```bash
git clone https://github.com/burtenshaw/mini-kwe
cd mini-kwe
uv venv --python 3.13
source .venv/bin/activate
uv pip install -e .
hf auth login
export BUCKET="YOUR_USERNAME/mini-kwe"
hf buckets create "$BUCKET" --private
bash cloud/build.sh office
mini-kwe 'Save totals.md with paid and pending totals by client, overall total and source.' \
  examples/receipts ./receipts-run
```

The example totals 397, of which 172 is paid. Check the files in
`receipts-run/outputs` against the input. Read `trace.json` for tool arguments,
observations, usage and the stop reason. A submitted answer alone does not
establish that the files are correct. To run again, use a new output directory.

The CLI stages a flat directory of regular CSV, XLSX, DOCX, PDF, XML, saved HTML, JSON,
Markdown and text files. It rejects hidden files, links and subdirectories.
Use only files you are authorized to process. Inputs and results stay in the
private HF bucket under `work/<run id>` until you delete them. The worker uses
Qwen/Qwen4-35B-A3B through the HF router with DeepInfra selected explicitly.
There is no local inference fallback. The default policy is `publisherkeep`.
`--policy` selects another ([tool study](docs/tool-study.md)).

## Scope

The office workspace reads text, including PDF page numbers and workbook tabs.
It writes text, CSV, Markdown, JSON, simple DOCX files and XLSX workbooks.
It cannot OCR scanned pages, recalculate formulas, verify visual layout or send
messages. Review artifacts before opening or acting on them. The AutomationBench
adapter uses simulated applications. The offline web adapter scores actions on
recorded Mind2Web pages. The browser controller acts on live, isolated sites
inside HF Jobs ([browser study](docs/browser-study.md),
[WebArena-Verified](docs/webarena.md)).

For the reproducible development and evaluation commands, see the
[evaluation guide](docs/evaluation.md). Agent behavior lives in
[agent.py](src/minikwe/agent.py), policies in [config.py](src/minikwe/config.py),
file tools in [office.py](src/minikwe/office.py) and the experiment controller
in [loop.py](cloud/loop.py).
