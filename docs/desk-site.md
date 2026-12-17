# Operations desk sandbox

The desk is a synthetic back office with tickets, expenses and projects. Each trial starts a fresh instance with six records in each workspace. The seed fixes the records, distractors, requested changes and conflict condition. Pair runs by family and seed and compare their initial state digests.

| Workspace | Seed holdout families | Additional families reserved for workflow holdout |
| --- | --- | --- |
| Tickets | `route_ticket`, `resolve_ticket` | `handoff_tickets` swaps two existing assignments |
| Expenses | `file_expense`, `audit_expense` | `replace_expense` removes one record and files a replacement |
| Projects | `schedule_project`, `create_project` | `staff_project` uses the owner of a support ticket |

Use the first six families for development and evaluate them on different seeds. Reserve the final three for the separate workflow holdout. The calling experiment chooses the seeds and enforces the split.

## What the browser sees

Chromium navigates normal links, searches records and submits forms at `https://desk.test/`. Playwright intercepts those requests in memory. The caller blocks service workers and denies all other requests. Each save shows the stored record, which survives a page refresh until the trial ends. Deletions require confirmation and return to the updated list.

Invalid forms preserve the draft and display a validation error. For seeds with `seed % 3 == 1`, the first valid create or edit also encounters a deliberately injected stale form. The app advances a revision without changing any record. It shows the latest saved values alongside the retained draft so the user can review and retry. The result distinguishes planned and triggered conflicts. A trial that never submitted a valid form did not experience the conflict.

## How completion is scored

Python holds the requested result separately from the rendered records. Completion requires every requested edit or deletion, exactly the requested additions, and preservation of every other field and record across all three workspaces. Auto-assigned IDs may differ for new records. Duplicate entries fail. Correcting a mistake before the end can restore a pass.

Only the final stored data determine success. Neither a completion message nor a particular click sequence earns credit. A pass establishes the saved outcome. It cannot establish that the agent inspected the readback or that it would succeed on a live service.

## Browser checks

With the project's private Hugging Face bucket configured and the browser runtime built, run the following from the repository root.

```bash
python cloud/browser_jobs.py check --target tests/browser/test_desk.py
```

The checks solve every family in Chromium with and without a conflict, verify persisted details after reload and exercise partial writes, duplicate entries, unintended edits and corrections. They use no model calls.

## Linked record changes

The [linked desk](../cloud/linked_desk.py) uses the same forms and verification rules. The two branches share the request, starting state and receipts. Both tell the agent that an import may run on saving a second distinct changed record. In `steady` the saved values remain intact. In `imported` the server tries to restore the first valid changed field of the earlier record to its starting value once. The second receipt still describes the second record accurately. The import uses the original values and the actual writes. It has no access to the requested solution in deciding which field to restore.

Tasks cover ticket assignment, expense approval, an exchange between two workspaces and five further workflows with reassignment, date, approval and ownership changes. The test pairs the conditions by their starting fingerprint, retaining both repeats in each bootstrap draw. A model can pass the exact-state check without checking the final list. A stricter readback measure requires the model to receive a separate view of every changed record after the last stored change. The two measures are reported separately.
