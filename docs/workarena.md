# WorkArena on Hugging Face Jobs

[WorkArena](https://github.com/ServiceNow/WorkArena) uses a real ServiceNow instance. The Python package is [Apache-2.0](https://github.com/ServiceNow/WorkArena/blob/e885130962f61fb64ac305497996a46cfc7d18f0/LICENSE). Access to the [benchmark instance pool](https://huggingface.co/datasets/ServiceNow/WorkArena-Instances) is separately gated. Its terms limit use to research and evaluation, exclude training and sensitive data, and ask users to avoid excessive load. Use one trial at a time.

## Public check

From the [evaluation setup](evaluation.md#reproduce-the-setup), use the same authenticated HF account and private `BUCKET`. The [launcher](../cloud/workarena.py) builds a separate CPU Basic runtime for [WorkArena 0.5.3](https://pypi.org/project/browsergym-workarena/0.5.3/), BrowserGym Core 0.14.3 and Playwright 1.44. The standard browser studies use a different Playwright release.

```bash
python cloud/workarena.py check
```

This command runs [the smoke tests](../tests/workarena/test_workarena.py) on HF Jobs. It checks all 33 atomic registrations, the 31 supported task signatures and real incident-sort configurations. It also exercises Chromium inputs in a local test document with a nested frame. No model or ServiceNow connection is needed. It saves the tested dependencies and version list in a hashed archive in the private bucket. The default `results/workarena_runtime.json` manifest identifies the archive, test source, build job and available task IDs. A passing check provides no benchmark score.

## Gated trial

The account holder must accept the [instance terms](https://huggingface.co/datasets/ServiceNow/WorkArena-Instances) and obtain access. The following check asks the Hub about permission without downloading the pool or starting an instance. A 403 stops live evaluation.

```bash
python cloud/workarena.py access
```

After approval, use a fresh output path for each trial. The live command checks access again before submitting the job.

```bash
python cloud/workarena.py run workarena.servicenow.sort-incident-list 419 results/wa-sort-review.json
python cloud/workarena.py run workarena.servicenow.sort-incident-list 419 results/wa-sort-baseline.json --policy pointmemorykeep
```

The [worker](../cloud/workarena_trial.py) lets the official package select an instance, set up a temporary user, generate the goal and authenticate Chromium. It runs the existing mini-kwe browser controller with Qwen4-35B-A3B through HF Inference Providers. Each attempt has the same 24-action, 32-call, 1,200-second, $0.25 and 16,384-token response limits as the other 16K browser studies. The controller reads the visible `gsft_main` frame and translates mouse coordinates relative to the frame's position and border. The package validates the final live state and receives the agent's DONE value for answer tasks. Completion requires terminal reward 1. Cleanup runs on leaving the task, including after a controller error.

The HF token is supplied through the job's secret store. The worker restricts page requests to the allocated origin, checks the goal and rendered observations for known credentials, and keeps raw outputs within the ephemeral job. Only aggregate metrics, task ID, seed, model, policy and provenance are exported. No instance URL, credential, page text or reasoning is included in the exported summary.

## Interpretation

The two top-level menu tasks and WorkArena++ are outside this adapter. The frame controller cannot inspect top-bar dialogs or switch into arbitrary popups. A live run can fail if the site requires another origin, if setup times out or if the provider resets an instance. Report such failures separately. Matched seeds aid comparison but cannot ensure identical records on separately allocated servers. Check the actual live validator and setup before drawing conclusions. A successful answer task can earn reward without demonstrating the model's retrieval path.
