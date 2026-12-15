"""Optional browser checks. Run with python tests/workbench_browser_smoke.py.

Serve only the built UI. All requests for book data and all writes use
in-memory examples. No local book, model process or real server is needed.
"""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright


class Static(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def exercise(page, url):
    state = {"status": "none"}
    calls, runs, errors = [], [], []
    book = dict(id="example", title="长街", last_completed_chapter=2, next_chapter_number=3,
                chapters=[dict(number=n, title=title, filename=str(n), hanzi=900)
                          for n, title in [(2, "一盏灯"), (1, "街口")]],
                validation=dict(ok=True, errors=[]), next_outline=dict(title="夜访", note="晚上敲门。"))
    page.on("pageerror", lambda error: errors.append(str(error)))

    def handle(route):
        path = urlparse(route.request.url).path
        if route.request.method == "GET":
            responses = {
                "/api/overview": dict(api_version=18, default_book_id="example", books=[book], jobs=[], runs=[]),
                "/api/overview-handoff": state,
                "/api/runs": dict(runs=runs),
                "/api/story-documents": dict(documents=[
                    dict(id="outline.md", title="章节大纲", content="# 第一卷\n第3章", revision="plan"),
                    dict(id="world.md", title="世界观", content="长街", revision="setting")]),
            }
            if path not in responses:
                errors.append(path)
                return route.abort()
            return route.fulfill(json=responses[path])
        payload = route.request.post_data_json
        action = path.rsplit("/", 1)[-1]
        calls.append(action)
        assert payload["book_id"] == "example" and payload["chapter"] == 3
        if action == "prepare":
            assert payload["request"] == "从敲门写起"
            state.update(status="pending", revision="v1", overview="有人敲门。" * 18)
        elif action == "save":
            state.update(revision="v2", overview=payload["content"])
            return route.fulfill(json={"revision": "v2"})
        elif action == "preview":
            assert payload["revision"] == "v2"
            state.update(preview=dict(content="# 第3章 夜访\n原来的正文。", digest="first"))
        elif action == "adjust":
            assert payload["digest"] == "first" and payload["question"] == "改结尾"
            state.update(preview=dict(content="# 第3章 夜访\n新正文。",
                                     previous=state["preview"]["content"], digest="second"))
        elif action == "restore":
            assert payload["digest"] == "second"
            state.update(preview=dict(content="# 第3章 夜访\n原来的正文。",
                                     previous=state["preview"]["content"], digest="third"))
        elif action == "confirm":
            assert payload["digest"] == "third"
            state.update(status="archived", preview=None)
        else:
            raise AssertionError(action)
        item = dict(id="test_"+action, kind="overview_"+action, status="success")
        runs.append(item)
        return route.fulfill(json={"run": item})

    def button(name):
        return page.get_by_role("button", name=name, exact=True)

    def layout():
        for width in (1340, 960, 390):
            page.set_viewport_size(dict(width=width, height=900))
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"), width

    page.route("**/api/**", handle)
    page.set_default_timeout(8000)
    page.goto(url)
    page.locator(".compose textarea").fill("从敲门写起")
    guide = page.get_by_role("dialog", name="小说工作台使用指南")
    button("使用指南").click()
    guide.get_by_text("本章想怎么写？", exact=True).wait_for()
    layout()
    for topic in guide.get_by_role("navigation").get_by_role("button").all():
        topic.click()
        assert guide.locator("article").inner_text()
        assert guide.evaluate("d => [d, ...d.querySelectorAll('nav,article')].every(e => e.scrollWidth <= e.clientWidth)")
    page.keyboard.press("Escape")
    button("看填写示例").click()
    guide.get_by_text("本章想怎么写？", exact=True).wait_for()
    guide.get_by_role("button", name="关闭").click()
    assert page.locator(".compose textarea").input_value() == "从敲门写起"
    assert not calls
    button("章节").click()
    page.get_by_label("搜索章号或标题").fill("街口")
    assert page.locator(".shelf-row").count() == 1
    button("小说资料").click()
    area = page.locator(".storydesk textarea")
    area.fill("暂存文字")
    button("世界观").click()
    button("创作").click()  # Playwright dismisses the unsaved changes dialog.
    button("章节大纲 •").click()
    assert area.input_value() == "暂存文字"
    page.once("dialog", lambda dialog: dialog.accept())
    button("创作").click()
    assert page.locator(".compose textarea").input_value() == "从敲门写起"
    page.locator(".compose .solid").click()
    plan = page.get_by_label("本章构思 · 可直接修改")
    plan.fill("改动后的内容。" * 10)
    state.update(overview="另一页面已保存。" * 9, revision="other")
    button("刷新状态").click()
    page.get_by_text("构思版本已更新", exact=False).first.wait_for()
    assert "改动后的内容" in page.locator(".story-note p").first.text_content()
    plan.fill("按新版本再改一遍。" * 8)
    button("确认并生成正文").click()
    page.locator(".paper").wait_for()
    layout()
    page.get_by_label("修改意见").fill("改结尾")
    assert button("确认归档").is_disabled()
    button("按意见修改").click()
    page.locator(".changes summary").click()
    assert "新正文" in page.locator(".differences").inner_text()
    page.once("dialog", lambda dialog: dialog.accept())
    button("恢复上一稿并重新审读").click()
    page.locator(".paper").get_by_text("原来的正文。", exact=True).wait_for()
    with page.expect_response("**/api/overview-handoff/confirm"):
        button("确认归档").click()
    assert calls == ["prepare", "save", "preview", "adjust", "restore", "confirm"]
    assert not errors, errors
    print("OK", calls)


if __name__ == "__main__":
    dist = Path(__file__).resolve().parents[1] / "web/dist"
    assert (dist / "index.html").is_file()
    with ThreadingHTTPServer(("127.0.0.1", 0), partial(Static, directory=str(dist))) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as play:
                browser = play.chromium.launch(channel="chrome", headless=True)
                exercise(browser.new_page(), f"http://127.0.0.1:{server.server_port}")
                browser.close()
        finally:
            server.shutdown()
