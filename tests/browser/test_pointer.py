"""Use actual mouse drags and the browser selection across unmodified widgets."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from browser_cases import SITE, MiniWoB, launch, sandbox

from minikwe.browser import Browser

if TYPE_CHECKING:
    from collections.abc import Iterator

    from playwright.sync_api import Browser as Engine

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.skipif(not SITE.is_dir(), reason="needs the MiniWoB++ site from the HF browser runtime")


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    with playwright.sync_playwright() as pw, launch(pw) as browser:
        yield browser


def click(driver: Browser, ref: str) -> None:
    assert driver.perform({"op": "CLICK", "id": ref}) == "executed"
    driver.observe()


@pytest.mark.parametrize(("seed", "absent"), [(352000, "absent123"), (352001, "missing456"), (352002, "no such text")])
def test_select_replace_and_submit_paragraph(engine: Engine, seed: int, absent: str) -> None:
    with sandbox(engine) as tab:
        task = MiniWoB("highlight-text", seed)
        task.start(tab)
        driver = Browser(tab, pointer=True)
        (text,) = [i for i in driver.observe().items if "highlight" in i and i["text"] != task.goal]
        action = {"op": "HIGHLIGHT", "id": text["ref"]}
        assert "unique" in driver.perform(action | {"value": absent})
        assert driver.perform(action) == "executed"
        assert driver.observe().item(action)["highlight"] == text["text"]
        click(driver, next(i["ref"] for i in driver.screen.items if i["text"] == "Submit"))
        assert task.verify()["passed"]


def test_reorder_one_item_and_reject_unavailable_targets(engine: Engine) -> None:
    with sandbox(engine) as tab:
        task = MiniWoB("drag-items", 352060)
        task.start(tab)
        driver = Browser(tab, pointer=True)
        rows = [i for i in driver.observe().items if i.get("movable")]
        source = next(j for j, i in enumerate(rows) if i["text"] in task.goal)
        assert "down by one" in task.goal
        action = {"op": "MOVE", "id": rows[source]["ref"]}
        assert "different" in driver.perform(action | {"to": rows[source]["ref"]})
        assert driver.perform(action | {"to": rows[source + 1]["ref"]}) == "executed"
        assert task.verify()["passed"]


def test_use_rendered_text_color_palette_and_submit(engine: Engine) -> None:
    with sandbox(engine) as tab:
        task = MiniWoB("text-editor", 352120)
        task.start(tab)
        driver = Browser(tab, pointer=True)
        assert "everything the color red" in task.goal
        (block,) = [i for i in driver.observe().items if "highlight" in i and i["tag"] == "p"]
        assert driver.perform({"op": "HIGHLIGHT", "id": block["ref"]}) == "executed"
        click(driver, next(i["ref"] for i in driver.observe().items if "palette" in i.get("format", "")))
        click(driver, next(i["ref"] for i in driver.screen.items if "rgb(230, 0, 0)" in i.get("format", "")))
        click(driver, next(i["ref"] for i in driver.screen.items if i["text"] == "Submit"))
        assert task.verify()["passed"]


def test_exact_visible_substring_and_no_cross_list_drag(engine: Engine) -> None:
    with sandbox(engine) as tab:
        tab.set_content(
            '<p>one two one</p><p hidden>never</p><ul><li draggable="true">a</li></ul><ul><li draggable="true">b</li></ul>'
        )
        driver = Browser(tab, pointer=True)
        text, a, b = driver.observe().items
        action = {"op": "HIGHLIGHT", "id": text["ref"]}
        assert "unique" in driver.perform(action | {"value": "one"})
        assert driver.perform(action | {"value": "two"}) == "executed"
        assert driver.observe().item(action)["highlight"] == "two"
        assert "same list" in driver.perform({"op": "MOVE", "id": a["ref"], "to": b["ref"]})


def test_move_to_rendered_grid_cell(engine: Engine) -> None:
    with sandbox(engine) as tab:
        task = MiniWoB("drag-items-grid", 452000)
        task.start(tab)
        assert task.goal == "Drag Eda to the top center."
        driver = Browser(tab, layout=True)
        items = [i for i in driver.observe().items if i.get("movable")]
        (source,) = [i for i in items if i["text"] == "Eda"]
        assert "row=3/3 column=1/3" in source["position"]
        (target,) = [i for i in items if "row=1/3 column=2/3" in i["position"]]
        assert driver.perform({"op": "MOVE", "id": source["ref"], "to": target["ref"]}) == "executed"
        assert task.verify()["passed"]


@pytest.mark.parametrize(("source", "target"), [(a, b) for a in range(9) for b in range(9) if a != b])
def test_grid_move_keeps_the_order_of_every_other_item(engine: Engine, source: int, target: int) -> None:
    with sandbox(engine) as tab:
        MiniWoB("drag-items-grid", 452001).start(tab)
        driver = Browser(tab, layout=True)
        before = [i for i in driver.observe().items if i.get("movable")]
        expected = [i["text"] for i in before]
        expected.insert(target, expected.pop(source))
        assert driver.perform({"op": "MOVE", "id": before[source]["ref"], "to": before[target]["ref"]}) == "executed"
        assert [i["text"] for i in driver.observe().items if i.get("movable")] == expected


@pytest.mark.parametrize(
    ("family", "seed", "goal", "position"),
    [
        ("click-color", 452120, "pink", "fill=rgb(255, 192, 203)"),
        ("grid-coordinate", 452180, "(2,2)", "row=1/5 column=5/5"),
    ],
)
def test_click_rendered_swatch_or_chart(engine: Engine, family: str, seed: int, goal: str, position: str) -> None:
    with sandbox(engine) as tab:
        task = MiniWoB(family, seed)
        task.start(tab)
        assert goal in task.goal
        assert not any("position" in i for i in Browser(tab, pointer=True).observe().items)
        driver = Browser(tab, layout=True)
        (target,) = [i for i in driver.observe().items if position in i.get("position", "")]
        click(driver, target["ref"])
        assert task.verify()["passed"]


def test_visible_svg_text_and_exclusion_of_hidden_shapes(engine: Engine) -> None:
    with sandbox(engine) as tab:
        tab.set_content(
            '<svg><text x="12" y="24">A</text><text x="72" y="24" opacity="0">private</text>'
            '<circle cx="40" cy="50" r="15" fill="green"/><rect width="15" height="15" display="none"/></svg>'
        )
        driver = Browser(tab, layout=True)
        text, circle = driver.observe().items
        assert text["text"] == "A" and "rgb(0, 128, 0)" in circle["position"]
        assert driver.perform({"op": "HOVER", "id": text["ref"]}) == "executed"
        assert tab.locator("svg text:hover").text_content() == "A"


def test_visible_text_size_and_noninteractive_reference(engine: Engine) -> None:
    with sandbox(engine) as tab:
        tab.set_content(
            '<svg width="100" height="44"><text x="12" y="24" font-size="24">I</text>'
            '<text x="52" y="24" font-size="12">W</text></svg>'
        )
        left, right = Browser(tab, visual=True).observe().items
        assert "font-size=24px" in left["position"] and "font-size=12px" in right["position"]
        assert not left["context"] and not right["context"]


def test_visible_grid_uses_painted_pixels_and_survives_changes(engine: Engine) -> None:
    with sandbox(engine) as tab:
        task = MiniWoB("number-checkboxes", 641051)
        task.start(tab)
        assert "Mean brightness" not in Browser(tab, layout=True).observe().body
        driver = Browser(tab, visual=True)
        screen = driver.observe()
        assert 'number "1"' in screen.body
        matrix = [[int(v) for v in row.split()] for row in screen.body.splitlines()[-7:]]
        assert all(len(row) == 4 and max(row) - min(row) > 40 and row[2] == max(row) for row in matrix)
        boxes = [x for x in screen.items if x["type"] == "checkbox"]
        assert "row=1/7 column=1/4" in boxes[0]["position"] and "row=7/7 column=4/4" in boxes[-1]["position"]
        click(driver, boxes[2]["ref"])
        assert driver.screen.item({"id": boxes[2]["ref"]})["checked"] == "true"
        assert screen.body == driver.screen.body
        tab.add_style_tag(content="img {opacity:0}")
        assert "Mean brightness" not in driver.observe().body


def test_hover_reflow_cannot_send_a_click_to_a_neighbor(engine: Engine) -> None:
    with sandbox(engine) as tab:
        tab.set_content(
            """<style>button { width:100px; height:40px }</style>
            <button onpointerenter="this.parentNode.append(this)" onclick="this.textContent='Used'">Move</button>
            <button onclick="this.textContent='Lost'">Keep</button>"""
        )
        driver = Browser(tab, stable=True)
        first = driver.observe().items[0]
        assert driver.perform({"op": "CLICK", "id": first["ref"]}).startswith("target changed")
        keep, moved = driver.observe().items
        assert keep["text"] == "Keep" and moved["text"] == "Move"
        click(driver, moved["ref"])
        assert [i["text"] for i in driver.screen.items] == ["Keep", "Used"]


def test_icon_with_a_transient_hover_image(engine: Engine) -> None:
    with sandbox(engine) as tab:
        task = MiniWoB("social-media", 592900)
        task.start(tab)
        driver = Browser(tab, stable=True)
        target = next(i for i in driver.observe().items if i["label"] == "like" and "@ignacio" in i["context"])
        click(driver, target["ref"])
        assert task.verify()["passed"]


def test_canvas_outline_uses_composited_pixels(engine: Engine) -> None:
    with sandbox(engine) as tab:
        tab.set_content(
            """<canvas width="96" height="80"></canvas>
            <script>
            const ctx=document.querySelector('canvas').getContext('2d');
            ctx.beginPath(); ctx.moveTo(48,6); ctx.lineTo(7,70); ctx.lineTo(89,70); ctx.fill();
            </script>"""
        )
        assert not Browser(tab, visual=True).observe().body
        driver = Browser(tab, focus=True)
        body = driver.observe().body
        assert "convex boundary" in body and body.count("], [") == 2
        tab.add_style_tag(content="body::after {content:'';position:fixed;inset:0;background:white}")
        assert not driver.observe().body
        tab.add_style_tag(content="body::after {display:none} canvas {opacity:0}")
        assert not driver.observe().body
