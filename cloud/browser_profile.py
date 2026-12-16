"""Deterministic model-card overlay for archived browser workers."""

import hashlib
import io
import zipfile

CONTROLLERS = {"b12": ["keymemory"], "b14": ["pointmemory", "brief"], "b16": ["guarded", "keymemory"]}

# Each change must apply exactly once to the archived source. Preserve prompts, sites, drivers and verifiers.
CHANGES = {
    "src/minikwe/upstream.py": [
        ("[BASH_TOOL], 4096, policy", "[BASH_TOOL], 16384 if router.keep else 4096, policy"),
        (
            "    with TemporaryDirectory() as work:",
            '    router.card = router.keep = policy == "upstreamkeep"\n    with TemporaryDirectory() as work:',
        ),
        (
            "        msg = super().query(messages)",
            '        del self.reasoning[sum(m["role"] == "assistant" for m in messages) :]\n        msg = super().query(messages)',
        ),
    ],
    "src/minikwe/agent.py": [
        ('if self.card and role == "agent":', 'if self.keep and role == "agent":'),
        (
            '        fields = {"content", "role", "tool_calls"}',
            '        self.usage[-1].update(sampling={k: payload[k] for k in sampling}, keep=self.keep, prior_chars=sum(len(m.get("reasoning") or "") for m in payload["messages"]))\n'
            '        fields = {"content", "role", "tool_calls"}',
        ),
    ],
    "src/minikwe/browser.py": [("    tokens: int = 4096", "    tokens: int = 16384")],
    "cloud/browser_upstream.py": [
        ('        suite="browser",', '        suite="browser",\n        policy="upstreamkeep",')
    ],
    "cloud/browser_trial.py": [
        (
            "        trial = episode(tab, case, policy, Path(work))",
            '        trial = episode(tab, case, policy.removesuffix("keep"), Path(work))\n        trial["policy"] = policy',
        ),
    ],
}


def overlay(archive: bytes) -> tuple[bytes, dict]:
    data = io.BytesIO()
    changes = {}
    with zipfile.ZipFile(io.BytesIO(archive)) as source, zipfile.ZipFile(data, "w") as target:
        for path in source.namelist():
            content = source.read(path)
            if path in CHANGES:
                for before, after in CHANGES[path]:
                    if content.count(before.encode()) != 1:
                        raise ValueError(f"Unexpected archived code in {path}")
                    content = content.replace(before.encode(), after.encode())
                compile(content, path, "exec")
                changes[path] = hashlib.sha256(content).hexdigest()
            target.writestr(zipfile.ZipInfo(path), content, compress_type=zipfile.ZIP_DEFLATED)
    assert changes.keys() == CHANGES.keys()
    return data.getvalue(), changes
