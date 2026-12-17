import inspect

import pytest

from minikwe.browser import Browser

workarena = pytest.importorskip("browsergym.workarena")
playwright = pytest.importorskip("playwright.sync_api")
trial = pytest.importorskip("workarena_trial")


def test_official_tasks_and_controller_contract():
    assert len(workarena.ATOMIC_TASKS) == 33 and len(trial.TASKS) == 31
    assert set(workarena.TASK_CATEGORY_MAP) - trial.TASKS.keys() == {
        "workarena.servicenow.all-menu",
        "workarena.servicenow.impersonation",
    }
    for task in trial.TASKS.values():
        inspect.signature(task).bind(seed=42, instance=None)
        assert "page" in inspect.signature(task.setup).parameters
        assert {"page", "chat_messages"} <= inspect.signature(task.validate).parameters.keys()
        assert list(inspect.signature(task.teardown).parameters) == ["self"]
    configs = trial.TASKS["workarena.servicenow.sort-incident-list"].all_configs()
    assert any(len(c["sort_fields"]) > 1 for c in configs)
    assert all(c["goal"] and len(c["sort_fields"]) == len(c["sort_dirs"]) for c in configs)


def test_frame_pointer_keyboard_and_credential_guard():
    with playwright.sync_playwright() as pw, pw.chromium.launch() as engine:
        page = engine.new_page()
        page.set_content("""<button>Outside the frame</button>
            <section><template shadowrootmode="open">
            <iframe name="gsft_main" style="position:absolute;left:300px;top:230px;border:6px solid black"
              srcdoc="<label>Subject<input></label>
                  <button onclick='document.querySelector(&quot;output&quot;).textContent=document.querySelector(&quot;input&quot;).value'>Save</button>
                  <output></output>"></iframe>
            </template></section>""")
        frame = trial.ServiceNowFrame(page, ("restricted string",))
        driver = Browser(frame, visual=True)
        start = driver.observe()
        assert "Outside" not in start.body
        field = next(i for i in start.items if i["editable"])
        assert driver.perform({"op": "TYPE", "id": field["ref"], "value": "Stored"}) == "executed"
        button = next(i for i in driver.observe().items if i["tag"] == "button")
        assert driver.perform({"op": "CLICK", "id": button["ref"]}) == "executed"
        assert "Stored" in driver.observe().body
        page.set_content("""<iframe name="gsft_main" srcdoc="<button>Reopen</button>"></iframe>""")
        assert driver.observe().body == "Reopen"
        page.frame(name="gsft_main").set_content("<p>restricted%20string</p>")
        with pytest.raises(ValueError, match="credential"):
            driver.observe()


def test_only_completed_answers_reach_the_validator():
    final = {"status": "done", "steps": [{"action": {"op": "DONE", "value": "Eight hours"}}]}
    assert trial.messages(final) == [{"role": "assistant", "message": "Eight hours"}]
    assert trial.messages({"status": "done", "steps": [{"action": {"op": "TYPE", "value": "search"}}]}) == []
    assert trial.messages({**final, "status": "budget"}) == []
    assert trial.messages({"status": "actions", "steps": []}) == []
