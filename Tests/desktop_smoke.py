"""Run the native menu and WKWebView against real counters and synthetic files."""

import os
import sys
import tempfile
from unittest.mock import patch
import time
import uuid
from concurrent.futures import Future
from pathlib import Path

import AppKit as NS
import Quartz
import webview
import WebKit
from PyObjCTools import AppHelper

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from App.catalog import Catalog
from App.disk_index import DiskIndex
from App.library import Library
from App.cleanup import execute
from App.targets import execute_targets
from App.chrome import PAGES
from sample_data import project_samples, registered_job
from sample_data import (install_peers, age_tree, put, CACHE, ROTATION, app_bundle, app_data, old_task,
                         disk_samples, populate, native_sessions, picture_samples, sessions, title_index)
from App.materials import SidebarSelection, material_mode
from App.preview import WINDOW_BUTTONS, create_preview
from App.statusbar import METRICS


def on_main(fn):
    result = Future()

    def run():
        try:
            result.set_result(fn())
        except Exception as exc:
            result.set_exception(exc)

    AppHelper.callAfter(run)
    return result.result(timeout=6)


def evaluate(window, script):
    # pywebview's evaluate_js uses eval(), which the production CSP disallows.
    result = Future()

    def complete(value, error):
        if error:
            result.set_exception(AssertionError(str(error.localizedDescription())))
        else:
            result.set_result(value)

    on_main(lambda: window.chrome.web.evaluateJavaScript_completionHandler_(script, complete))
    return result.result(timeout=5)


def bitmap_patch(window, x, y, width, height):
    """Read only the synthetic WKWebView, never the screen or other apps."""
    result = Future()

    def finish(image, error):
        if error:
            result.set_exception(RuntimeError(str(error)))
            return
        result.set_result(NS.NSBitmapImageRep.imageRepWithData_(image.TIFFRepresentation()))

    def read():
        cfg = WebKit.WKSnapshotConfiguration.new()
        cfg.setRect_(NS.NSMakeRect(x, y, width, height))
        cfg.setAfterScreenUpdates_(True)
        window.chrome.web.takeSnapshotWithConfiguration_completionHandler_(cfg, finish)

    on_main(read)
    return result.result(timeout=6)


def check_optics(window):
    """Probe a small patch of this test's web document. No desktop access."""
    js = lambda script: evaluate(window, script)
    x, y = js("""(() => {
      const sheet = document.querySelector('.sheet')
      sheet.style.animation = 'none'
      const x = sheet.offsetLeft, y = sheet.offsetTop + 60
      const strip = document.createElement('div')
      strip.id = 'optics-test'
      strip.style.cssText = 'position:absolute;z-index:10;background:white;width:90px;height:70px'
      strip.style.left = x - 30 + 'px'
      strip.style.top = y - 30 + 'px'
      const edge = document.createElement('div')
      edge.style.cssText = 'position:absolute;inset:0 0 0 37px;background:black'
      strip.append(edge)
      document.querySelector('.layout').append(strip)
      return [x, y]
    })()""")

    def sample():
        bitmap = bitmap_patch(window, x - 12, y - 4, 40, 8)
        scale = bitmap.pixelsWide() / 40
        values = []
        for offset in (-9, 2, 18):
            pixel = bitmap.colorAtX_y_(int((offset + 12) * scale), bitmap.pixelsHigh() // 2)
            values.append(round(255 * pixel.colorUsingColorSpace_(NS.NSColorSpace.sRGBColorSpace()).redComponent()))
        return values

    # Keep blur, controls, color scheme and content unchanged between samples.
    # Only vary the refraction strength. At +2 px the bent ray reaches the black
    # half of the strip. The white control point outside the lens must not move.
    try:
        # An feImage can still be decoding on WebKit's first paint. A softened
        # black control patch signals filter readiness independently of bending.
        deadline = time.monotonic() + 3
        bent = sample()
        while bent[2] == 0 and time.monotonic() < deadline:
            time.sleep(.04)
            bent = sample()
        assert bent[2] > 0, "Sheet filter did not finish rendering"
        js("document.querySelector('feDisplacementMap').setAttribute('scale', '0')")
        flat = sample()
        print("Sheet pixels (outside, just inside, center)", bent, flat)
        assert abs(bent[0] - flat[0]) < 5 and flat[0] > 170, "Outside region changed"
        assert flat[1] - bent[1] > 90, "No measurable edge refraction"
        assert abs(bent[2] - flat[2]) < 6, "Flat center changed"
    finally:
        js("document.querySelector('#optics-test')?.remove()")


def check_search_surface(window):
    """Fine stripes simulate text strokes behind the rim and the search field."""
    js = lambda script: evaluate(window, script)
    x, y, w, h = js("""(() => {
      const s = document.querySelector('.sheet')
      const stripes = document.createElement('div')
      stripes.id = 'text-probe'
      stripes.style.cssText = 'position:absolute;inset:0;z-index:20;' +
        'background:repeating-linear-gradient(0deg,black 0 3px,white 3px 6px)'
      document.querySelector('.layout').append(stripes)
      return [s.offsetLeft, s.offsetTop, s.offsetWidth, s.offsetHeight]
    })()""")

    def surface(expanded):
        # Use one render for the sheet and a positive control. WebKit can
        # omit the composited background in very narrow snapshots.
        image = bitmap_patch(window, x - 36, y, w + 36, h)
        scale = image.pixelsWide() / (w + 36)

        def contrast(dx, dy):
            col = int((36 + dx) * scale)
            pixels = [image.colorAtX_y_(col, row)
                      .colorUsingColorSpace_(NS.NSColorSpace.sRGBColorSpace()).redComponent()
                      for row in range(int(dy * scale), int((dy + 12) * scale))]
            return max(pixels) - min(pixels)

        assert contrast(-30, 78) > .55, "Missing control stripes outside search"
        assert contrast(3, 78) < .20, "Sharp text exposed at the refracted edge"
        assert contrast(w - 95, 76) < .06, "Search field is transparent"
        if expanded:
            assert contrast(9, h - 55) < .20, "Results exposed background text"
        else:
            assert contrast(9, h - 55) > .55, "Old filter left a blurred rectangle"

    def verify(expanded):
        deadline = time.monotonic() + 3
        while True:
            height = js("document.querySelector('.sheet').offsetHeight")
            if (expanded and height == h) or (not expanded and height < h - 60):
                break
            if time.monotonic() >= deadline:
                raise AssertionError("Search results did not change height")
            time.sleep(.04)
        # Test both the first visible frame and the decoded, transparent lens.
        surface(expanded)
        while not js("!!document.querySelector('.sheet-lens.ready')"):
            if time.monotonic() >= deadline:
                raise AssertionError("Search filter did not become ready")
            time.sleep(.04)
        surface(expanded)

    def search(value):
        js("""(() => {
          const input = document.querySelector('.search-box input')
          input.value = '%s'
          input.dispatchEvent(new Event('input'))
        })()""" % value)

    try:
        verify(expanded=True)
        search("no-matching-session")
        verify(expanded=False)
        search("")
        verify(expanded=True)
    finally:
        js("document.querySelector('#text-probe')?.remove()")


def main(*, startup=False, media=False, records=False, pictures=False, disk=False, workspace=False):
    suite = "app.agentdisk.test." + uuid.uuid4().hex
    preferences = NS.NSUserDefaults.alloc().initWithSuiteName_(suite)
    temp = tempfile.TemporaryDirectory()
    home = Path(temp.name).resolve()
    populate(home)
    task = old_task(home)
    if workspace:
        preferences.setObject_forKey_("local", "cleanupAnalyzer")
        project_samples(home)
        put(home, "Downloads/test.dat")
        initial = Library(home)
        try:
            registered_job(initial.jobs)
        finally:
            initial.close()
    if disk:
        preferences.setObject_forKey_("local", "cleanupAnalyzer")
        disk_samples(home)
    if records:
        preferences.setObject_forKey_("local", "cleanupAnalyzer")
        code, claude = sessions(home)
        index = title_index(home)
        native_sessions(home)
    if pictures:
        preferences.setObject_forKey_("local", "cleanupAnalyzer")
        recent = picture_samples(home)
    if media:
        preferences.setObject_forKey_("local", "cleanupAnalyzer")
        sample = b"media" * 220000
        copy = put(task, "work/film.mp4", sample)
        original = put(task, "outputs/final.mp4", sample)
        age_tree(task, 14)
    app = app_bundle(home)
    app_data(home)
    calls = install_peers(home)
    window = create_preview(focus=False, preferences=preferences, data_home=home)
    js = lambda script: evaluate(window, script)
    checks = []
    finished = Future()

    def expect(name, test, timeout=4):
        deadline = time.monotonic() + timeout
        while not test():
            if time.monotonic() > deadline:
                raise AssertionError(name)
            time.sleep(.04)
        checks.append(name)

    def native(name, test):
        expect(name, lambda: on_main(lambda: test(window.chrome)))

    def click(key):
        if key == "history":
            click("plan")
            label = "操作记录"
            selector = f'.page-title [aria-label="{label}"]'
            expect(label + " entry", lambda: js(f"!!document.querySelector('{selector}')"))
            js(f"document.querySelector('{selector}').click()")
            return
        on_main(lambda: window.chrome.buttons[key].performClick_(None))

    def status(name, test):
        expect(name, lambda: on_main(lambda: test(window.status)))

    def check_scrolling_search(selector):
        # Exercise a real scrolling layer, not an overlay above the scroll views.
        js("""(() => {
          const list = document.querySelector('%s')
          const probe = document.createElement('div')
          probe.id = 'scroll-probe'
          probe.style.cssText = 'height:1000px;background:repeating-linear-gradient(0deg,black 0 3px,cyan 3px 6px)'
          list.prepend(probe)
          const scroller = list.closest('.entry-list,.session-list,.member-list,.workspace')
          // The dates and excerpt can put the file list below the search sheet.
          if (list.matches('.member-list')) list.scrollIntoView({block: 'center'})
          scroller.scrollTop = 60
        })()""" % selector)
        click("search")
        expect(selector + " behind search", lambda: js("""
          !!document.querySelector('.sheet-lens.ready') && !!document.querySelector('.search-results .file-row')
        """))
        x, y, direction, bottom = js("""(() => {
          const sheet = document.querySelector('.sheet').getBoundingClientRect()
          const list = document.querySelector('#scroll-probe').parentElement.getBoundingClientRect()
          const left = list.left < sheet.left
          return [left ? sheet.left : sheet.right, Math.max(sheet.top + 130, list.top + 30),
                  left ? 1 : -1, Math.min(sheet.bottom - 24, list.bottom)]
        })()""")
        assert y + 12 < bottom, selector + " probe must overlap the search sheet"

        def glass(chrome):
            # WKWebView.takeSnapshot can omit independently composited layers.
            # Read only this test's own synthetic window, never the desktop.
            image = Quartz.CGWindowListCreateImage(
                Quartz.CGRectNull, Quartz.kCGWindowListOptionIncludingWindow, chrome.window.windowNumber(),
                Quartz.kCGWindowImageBoundsIgnoreFraming | Quartz.kCGWindowImageNominalResolution)
            bitmap = NS.NSBitmapImageRep.alloc().initWithCGImage_(image)

            def colors(offset):
                column = round(chrome.web.frame().origin.x + x + direction * offset)
                return [bitmap.colorAtX_y_(column, round(y) + i)
                        .colorUsingColorSpace_(NS.NSColorSpace.sRGBColorSpace()) for i in range(12)]

            outside = [p.greenComponent() for p in colors(-28)]
            inside = colors(15)
            green = [p.greenComponent() for p in inside]
            # Cyan must remain visible inside the sheet, with no sharp stripes.
            return (max(outside) - min(outside) > .55 and max(green) - min(green) < .10
                    and min(green) - max(p.redComponent() for p in inside) > .20)

        native(selector + " retains color without text strokes", glass)
        js("document.querySelector('.sheet .close').click()")
        native(selector + " unblocked", lambda c: not c.state["modal"])
        assert js("""(() => {
          const probe = document.querySelector('#scroll-probe')
          const list = probe.closest('.entry-list,.session-list,.member-list,.workspace')
          const restored = list.scrollTop === 60 && getComputedStyle(list).overflowY === 'auto'
          probe.remove()
          return restored
        })()"""), selector

    def test_background():
        bar = window.status

        def choose(item):
            item.menu().performActionForItemAtIndex_(item.menu().indexOfItem_(item))

        def exercise_menu():
            menu = bar.item.menu()
            bar.menuWillOpen_(menu)
            try:
                assert menu.itemAtIndex_(0).view() == bar.summary
                assert bar.summary.reading is bar.reading and bar.summary.history == tuple(bar.history)
                assert "磁盘" in bar.summary.accessibilityLabel() and "GiB" in bar.summary.accessibilityLabel()
                for key in METRICS:
                    choose(bar.choices[key])
                    assert bar.metric == preferences.stringForKey_("metric") == key
                    assert bar.item.button().image().isTemplate()
                    assert bar.choices[key].state() and sum(row.state() for row in bar.choices.values()) == 1
                button = bar.item.button()
                hint = button.accessibilityLabel()
                assert "内存" in hint and "CPU" in hint
                width = button.image().size().width
                choose(bar.compact_choice)
                assert button.image().size().width < width and button.accessibilityLabel() == hint
                assert bar.compact and bar.compact_choice.state() and preferences.boolForKey_("chartsOnly")
                assert all(not text for _, _, text in bar.parts)
                choose(bar.choices["disk"])
                assert not button.title() and bar.parts[0][2] == ""
                assert tuple(button.image().size()) == (36, 18) and button.image().isTemplate()
                assert "磁盘可用" in button.toolTip() and "%" in button.accessibilityLabel()
                choose(bar.choices["both"])
                choose(bar.compact_choice)
                assert button.image().size().width == width and not bar.compact
                for interval in (5, 1):
                    timer = bar.timer
                    choose(bar.speed.submenu().itemWithTag_(interval))
                    assert not timer.isValid() and bar.timer.timeInterval() == interval
                    assert preferences.integerForKey_("interval") == interval
                    assert tuple(bar.history) == (None,)
            finally:
                bar.menuDidClose_(menu)

        status("CPU warmed up", lambda b: b.reading.cpu is not None and 0 <= b.reading.cpu <= 100)
        on_main(exercise_menu)
        checks.append("metrics, live menu, timer and preferences")
        on_main(lambda: window.native.standardWindowButton_(NS.NSWindowCloseButton).performClick_(None))
        status("close keeps menu", lambda b: NS.NSApp.isHidden() and not b.window.isVisible()
               and b.stays_open() and b.timer.isValid())
        before = on_main(lambda: bar.reading)
        status("new sample while hidden", lambda b: b.reading is not before and b.reading.cpu is not None)
        on_main(lambda: choose(bar.item.menu().itemWithTitle_("打开 AgentDisk")))
        status("reopen", lambda b: not NS.NSApp.isHidden() and b.window.isVisible())
        native("same active page", lambda c: c.selected == "sessions" and c.state["count"] == 1)
        on_main(lambda: bar.wake_(None))
        status("new CPU baseline on wake", lambda b: b.reading.cpu is None and tuple(b.history) == (None,))
        status("load after wake", lambda b: b.reading.cpu is not None)

    def quick_aligned():
        rect = js("""(() => {
            const r = document.querySelector('.quick-slot').getBoundingClientRect()
            return [r.left, r.top, r.width, r.height]
        })()""")
        def native_frame():
            c = window.chrome
            frame = c.buttons["quick"].frame()
            return (frame.origin.x - c.web.frame().origin.x,
                    c.web.frame().size.height - frame.origin.y - frame.size.height,
                    frame.size.width, frame.size.height)
        return all(abs(x - y) < 1 for x, y in zip(rect, on_main(native_frame)))

    def verify():
        if not window.events.loaded.wait(20):
            raise RuntimeError("Preview did not load")
        native("bridge ready", lambda c: c.ready and c.state["count"] == 1)
        native("cleanup first, no consent modal on launch", lambda c:
               c.selected == "plan" and c.window.attachedSheet() is None and len(PAGES) == 5)
        expect("ready to act before AI", lambda: js("""
          !!document.querySelector('.ask-analysis') && document.querySelectorAll('.risk-header').length === 4 &&
          !document.querySelector('.cleanup-plan input[type=checkbox]:checked, .cleanup-filters')
        """))
        native("native safe action", lambda c: not c.buttons["quick"].isHidden() and c.buttons["quick"].isEnabled())
        expect("safe action aligned", quick_aligned)
        assert not calls.exists()
        js("document.querySelector('.ask-analysis').click()")
        native("explicit first-use consent", lambda c: c.window.attachedSheet() is not None)
        assert not calls.exists()
        on_main(lambda: window.native.endSheet_returnCode_(window.native.attachedSheet(), NS.NSAlertThirdButtonReturn))
        expect("one automatic scan already analyzed", lambda: calls.exists() and calls.read_text().splitlines() == ["codex"]
               and js("!!document.querySelector('.analysis-line.done')"))
        assert not preferences.stringForKey_("cleanupAnalyzer")
        click("plan")
        expect("suggestions before risk details", lambda: js("""
          !!document.querySelector('.suggestions [data-action=tasks] button') &&
          !!document.querySelector('.suggestions [data-action=logs] button') &&
          !!document.querySelector('.plan-tabs') && !document.querySelector('.risk-list').offsetHeight
        """))
        expect("agent result before user interaction", lambda: js("""
          document.querySelector('.analysis-line.done')?.innerText.includes('Codex 已分析') &&
          document.querySelector('.tier-safe')?.innerText.includes('可重建缓存') &&
          document.querySelector('.tier-caution')?.innerText.includes('历史日志') &&
          !document.querySelector('.cleanup-plan input[type=checkbox]:checked')
        """))
        js("document.querySelector('.suggestions [data-action=tasks] button').click()")
        expect("work suggestion opens high-risk review", lambda: js("""
          document.querySelector('.tier-danger .risk-header').getAttribute('aria-expanded') === 'true' &&
          document.querySelector('.risk-list').offsetHeight > 0
        """))
        expect("lazy task list", lambda: js("!!document.querySelector('.task-row .file-row')"))
        click("settings")
        native("no safe action over sheets", lambda c: c.buttons["quick"].isHidden())
        expect("settings for in-place theme change", lambda: js("!!document.querySelector('.theme-options button')"))
        for index, name in ((1, "light"), (2, "dark"), (0, "auto")):
            js(f"document.querySelectorAll('.theme-options button')[{index}].click()")
            expect("task text follows " + name, lambda: js("""
              (() => {
                const stage = document.querySelector('.ad-stage')
                const text = getComputedStyle(stage).color
                return stage.classList.contains('""" + name + """') &&
                  ['.task-row button.file-row > span', '.task-row button.file-row > b'].every(q =>
                    getComputedStyle(document.querySelector(q)).color === text)
              })()
            """))
        js("document.querySelector('.close').click()")
        native("restore auto theme", lambda c: not c.state["modal"])
        click("plan")
        expect("back to overview", lambda: js("!!document.querySelector('.ring-label')"))
        status("default menu bar", lambda b: b.stays_open() and b.timer.timeInterval() == 2
               and b.item.button().image().isTemplate() and b.item.button().image().size().height == 18
               and "内存" in b.item.button().accessibilityLabel() and b.parts[0][2].endswith("%"))
        js("""(() => {
          const bridge = window.webkit.messageHandlers.agentDiskChrome
          bridge.postMessage({ showMenuBar: false, keepRunning: 1 })
          bridge.postMessage({ showMenuBar: false, keepRunning: false, extra: true })
        })()""")
        native("traffic lights", lambda c: all(
            not c.window.standardWindowButton_(button).isHidden() for button in WINDOW_BUTTONS))
        native("transparent window", lambda c: c.window.hasShadow() and not c.window.isOpaque()
               and c.window.backgroundColor().alphaComponent() == 0)
        native("native controls outside WebView", lambda c:
               c.web.frame().origin.x == c.sidebar.frame().size.width
               and c.buttons["plan"].isDescendantOf_(c.sidebar)
               and c.buttons["scan"].isDescendantOf_(c.actions))

        def aligned(c):
            rows = [c.buttons[key] for key in (*PAGES, "settings")]
            positions = {b.frame().origin.x + b.image().size().width for b in rows}
            return (len(positions) == 1 and all(b.title() == b.accessibilityLabel() for b in rows)
                    and all(b.image().isTemplate() for b in rows))

        native("common sidebar text column", aligned)
        def toolbar_aligned(c):
            width, height = c.root.bounds().size
            actions = c.actions.frame()
            return (NS.NSMaxX(actions) == width - 24 and NS.NSMidY(actions) == height - 34
                    and NS.NSMidY(c.buttons["toggle"].frame()) == NS.NSMidY(actions))

        native("native toolbar inset and centerline", toolbar_aligned)
        baseline = on_main(lambda: material_mode(False, window.chrome.workspace))
        native("system material", lambda c: c.mode == baseline)

        def flush_sidebar(c):
            controls = c.buttons["plan"].superview()
            return (c.sidebar.frame() == NS.NSMakeRect(0, 0, c.web.frame().origin.x, c.web.frame().size.height)
                    and controls.frame() == c.sidebar.bounds()
                    and c.selection.superview() == controls
                    and NS.NSMidX(c.selection.frame()) == c.sidebar.bounds().size.width / 2
                    and NS.NSMidY(c.selection.frame()) == NS.NSMidY(c.buttons[c.selected].frame())
                    and c.selection.frame().size.width == (38 if c.compact else c.sidebar.bounds().size.width - 24))

        native("sidebar flush with window", flush_sidebar)
        if baseline != "solid":
            def check_material(c):
                effect = c.sidebar
                layer = effect.layer()
                return (isinstance(effect, NS.NSVisualEffectView)
                        and effect.blendingMode() == NS.NSVisualEffectBlendingModeBehindWindow
                        and effect.material() == NS.NSVisualEffectMaterialPopover
                        and effect.state() == NS.NSVisualEffectStateActive
                        and effect.alphaValue() == 1 and effect.maskImage() is None
                        and (layer is None or layer.borderWidth() == layer.cornerRadius() == 0)
                        and c.buttons["plan"].superview().superview() == effect)
            native("single edge-to-edge sidebar backdrop", check_material)
        if baseline == "liquid":
            native("actual glass content", lambda c:
                   c.selection.isKindOfClass_(NS.NSClassFromString("NSGlassEffectView"))
                   and c.selection.cornerRadius() == 19
                   and c.actions.isKindOfClass_(NS.NSClassFromString("NSGlassEffectContainerView"))
                   and all(any(view.isKindOfClass_(NS.NSClassFromString("NSGlassEffectView"))
                               and view.contentView() == c.buttons[key]
                               for view in c.actions.contentView().subviews())
                           for key in ("search", "scan")))
        elif baseline == "vibrancy":
            native("highlight and toolbar blending", lambda c:
                   isinstance(c.selection, SidebarSelection) and c.selection.hitTest_((12, 12)) is None
                   and c.buttons["scan"].superview().blendingMode() == NS.NSVisualEffectBlendingModeWithinWindow)

        expect("no backdrop or web chrome", lambda: js("""
          !!document.querySelector('.desktop .toolbar.pywebview-drag-region') &&
          !document.querySelector('.tide, .lights, .side, .tools') &&
          getComputedStyle(document.querySelector('.ad-window')).backgroundImage === 'none'
        """))
        expect("no horizontal overflow", lambda: js("document.documentElement.scrollWidth <= innerWidth"))
        expect("offline chart", lambda: js("""
          !performance.getEntriesByType('resource').length &&
          document.querySelector('.ring-label strong').textContent.endsWith('%') &&
          document.querySelector('.capacity').textContent.includes('GiB') &&
          document.querySelector('.tier-danger').textContent.includes('工作文件') &&
          !document.body.innerText.includes('示例')
        """))
        click("settings")
        native("modal blocking", lambda c: c.state["modal"] and c.actions.isHidden()
               and not c.buttons["plan"].isEnabled())
        if baseline != "solid":
            expect("refraction active", lambda: js("!!document.querySelector('.sheet-lens.ready feImage')"))
            check_optics(window)
            checks.append("pixel displacement")
            js("document.querySelectorAll('.theme-options button')[1].click()")
            native("light appearance", lambda c: c.window.appearance().name() == NS.NSAppearanceNameAqua)
            js("document.querySelector('.close').click()")
            native("close settings", lambda c: not c.state["modal"])
            click("search")
            expect("light results loaded", lambda: js("!!document.querySelector('.search-results button')"))
            check_search_surface(window)
            checks.append("light search rim, field and resized sheet")
            js("document.querySelector('.close').click()")
            native("clear search filter", lambda c: not c.state["modal"])
            click("settings")
            expect("reopen settings", lambda: js("!!document.querySelector('.theme-options')"))
        js("document.querySelectorAll('.theme-options button')[2].click()")
        native("appearance sync", lambda c: c.window.appearance() and c.window.appearance().name() == NS.NSAppearanceNameDarkAqua)
        js("document.querySelector('[role=switch]').click()")
        native("opaque fallback", lambda c: c.mode == 'solid' and isinstance(c.sidebar, NS.NSBox)
               and isinstance(c.selection, NS.NSBox))
        expect("optics disabled", lambda: js("!document.querySelector('.sheet-lens')"))
        js("document.querySelector('[role=switch]').click()")
        native("restore material", lambda c: c.mode == baseline)
        expect("menu preferences", lambda: js("document.querySelectorAll('.menu-options input:checked').length") == 2)
        status("invalid options ignored", lambda b: b.stays_open() and b.timer.isValid())
        js("document.querySelectorAll('.menu-options input')[1].click()")
        status("foreground only", lambda b: not b.stays_open() and b.timer.isValid())
        js("document.querySelectorAll('.menu-options input')[1].click()")
        status("restore background", lambda b: b.stays_open())
        old_timer = on_main(lambda: window.status.timer)
        js("document.querySelector('.menu-options input').click()")
        status("monitor stopped", lambda b: not b.stays_open() and not old_timer.isValid()
               and b.item is None and b.monitor is None and not b.history and b.summary is None
               and not preferences.boolForKey_("showMenuBar"))
        js("document.querySelector('.menu-options input').click()")
        status("monitor restored", lambda b: b.stays_open() and b.timer.isValid())
        js("document.querySelector('.close').click()")
        native("unblocked", lambda c: c.buttons["plan"].isEnabled() and not c.actions.isHidden())
        click("toggle")
        native("compact sidebar", lambda c: c.compact and c.web.frame().origin.x == c.sidebar.frame().size.width < 100)
        native("flush sidebar with circular selection", lambda c: flush_sidebar(c) and c.selection.frame().size.height == 38)
        native("centered compact icons", lambda c: all(
            b.frame().origin.x + b.frame().size.width / 2 == c.sidebar.frame().size.width / 2
            and not b.title() for key, b in c.buttons.items() if key in (*PAGES, "settings")))
        click("sessions")
        native("circular selection follows active icon", lambda c: c.selected == "sessions" and flush_sidebar(c))
        click("toggle")
        native("alignment after restoring sidebar", lambda c: aligned(c) and flush_sidebar(c))
        expect("sessions from native control", lambda: js("!!document.querySelector('.inspector h2')"))
        js("""(() => {
          const filter = document.querySelector('[aria-label="会话来源"]')
          filter.value = 'codex'
          filter.dispatchEvent(new Event('change'))
        })()""")
        expect("source filter", lambda: js("document.querySelector('.inspector h2')?.textContent") == "Codex · 12345678")
        js("document.querySelector('.inspector button.pill').click()")
        expect("persist mark", lambda: js("document.querySelector('.inspector button.pill').textContent.trim()") == "已保留")
        expect("real session file", lambda: js("document.querySelector('.member-list').textContent.includes('rollout-')"))
        if baseline != "solid":
            check_scrolling_search(".session-list")
            check_scrolling_search(".member-list")
        click("search")
        expect("native search", lambda: js("document.activeElement?.type") == "search")
        if baseline != "solid":
            expect("search results loaded", lambda: js("!!document.querySelector('.search-results button')"))
            check_search_surface(window)
            checks.append("dark search rim, field and resized sheet")
        js("""(() => {
          const input = document.querySelector('.search-box input')
          input.value = '87654321'
          input.dispatchEvent(new Event('input'))
        })()""")
        expect("filtered search", lambda: js("document.querySelectorAll('.search-results button').length") == 1)
        js("document.querySelector('.search-results button').click()")
        native("close search", lambda c: not c.state["modal"])
        expect("search result", lambda: js("document.querySelector('.inspector h2')?.textContent") == "Claude Code · 87654321")
        js("document.querySelector('.inspector button.pill').click()")
        expect("preserved session", lambda: js("document.querySelector('.inspector button.pill').innerText.includes('已保留')"))
        native("badge counts only safe files", lambda c: c.badge.stringValue() == "1")
        click("plan")
        js("document.querySelectorAll('.plan-tabs [role=radio], .plan-tabs button')[2].click()")
        expect("collapsed risk tiers", lambda: js("""
          document.querySelector('.risk-list').offsetHeight > 0 && document.querySelectorAll('.risk-header').length === 4
        """))
        js("document.querySelectorAll('.risk-header:enabled:not([data-level=protected])').forEach(b => b.click())")
        expect("protected debug log", lambda: js("""
          document.querySelectorAll('.plan-item input').length === 2 &&
          !document.querySelector('.tier-caution').innerText.includes('Claude Code 调试日志')
        """))
        js("document.querySelector('.tier-safe input').click()")
        expect("manual selection stays separate", lambda: js("""
          !!document.querySelector('.tier-safe input:checked') &&
          !document.querySelector('.tier-caution input:checked, .old-tasks input:checked')
        """))
        native("no one-click for a manual selection", lambda c: c.buttons["quick"].isHidden())
        js("document.querySelector('.review-buttons .primary').click()")
        native("native confirmation", lambda c: c.window.attachedSheet() is not None)
        on_main(lambda: window.native.endSheet_returnCode_(window.native.attachedSheet(), NS.NSAlertFirstButtonReturn))
        expect("rejected", lambda: js("document.body.innerText.includes('未移动任何文件')"))
        assert (home / ROTATION).is_file()
        js("document.querySelector('.notice button').click()")
        expect("cancel keeps checks", lambda: js("document.querySelectorAll('.file-choices input:checked').length") == 1)
        expect("task collapsed by default", lambda: js("!!document.querySelector('.task-row [aria-expanded=false]')"))
        js("document.querySelector('.task-row .file-row').click()")
        expect("only work and tmp can be checked", lambda: js("""
          document.querySelectorAll('.expanded-task input').length === 2 &&
          !document.querySelector('.expanded-task input:checked') &&
          document.querySelector('.protected-item').innerText.includes('outputs')
        """))
        js("""document.querySelector('.plan-item input[aria-label="工作文件 (work)"]').click()""")
        js("document.querySelector('.review-buttons .primary').click()")
        native("mixed cleanup confirmation", lambda c: c.window.attachedSheet() is not None)

        def sheet_views(c):
            def children(view):
                yield view
                for child in view.subviews():
                    yield from children(child)
            return list(children(c.window.attachedSheet().contentView()))

        def has_paths(c):
            views = sheet_views(c)
            if not any("KiB" in v.stringValue() and "保留 outputs" in v.stringValue()
                       for v in views if isinstance(v, NS.NSTextField)):
                return False
            text = [v.string() for v in views if isinstance(v, NS.NSTextView) and not v.isEditable()]
            return any(str(task / "work") in t and str(home) in t and len(t.splitlines()) >= 3
                       and str(task / "outputs") not in t for t in text)

        native("all selected paths in read-only system sheet", has_paths)
        on_main(lambda: window.native.endSheet_returnCode_(window.native.attachedSheet(), NS.NSAlertFirstButtonReturn))
        expect("work rejected", lambda: js("document.body.innerText.includes('未移动任何文件')"))
        assert (task / "work/notes.md").exists() and (task / "outputs/booklet.pdf").exists()
        js("document.querySelector('.notice button').click()")
        expect("two checks retained", lambda: js("document.querySelectorAll('.cleanup-plan input[type=checkbox]:checked').length") == 2)
        js("document.querySelector('.task-row .file-row').click()")
        expect("collapsing clears directory only", lambda: js("""
          document.querySelector('.review-buttons')?.innerText.includes('已选 1 项') &&
          !document.querySelector('.expanded-task')
        """))
        assert calls.read_text().splitlines() == ["codex"]
        click("settings")
        expect("one time agent option", lambda: js("""
          document.querySelector('.agent-settings select')?.value === 'ask' &&
          document.querySelector('.agent-settings select').textContent.includes('仅本次授权')
        """))
        js("document.querySelector('.agent-settings summary').click()")
        js("document.querySelector('.agent-settings details .toggle-row button').click()")
        expect("optional ACP handshake", lambda: js("document.querySelector('.agent-settings').innerText.includes('握手成功')"))
        js("document.querySelector('.close').click()")
        native("close agent settings", lambda c: not c.state["modal"])
        click("apps")
        expect("only fixture application", lambda: js("document.querySelectorAll('.app-row').length") == 1)
        expect("workspace app icon", lambda: js("document.querySelector('.app-row img')?.naturalWidth") == 64)
        if baseline != "solid":
            check_scrolling_search(".apps-view")
        js("document.querySelector('.app-row').click()")
        expect("user app files, none checked", lambda: js("""
          document.querySelectorAll('.apps-view input').length === 4 &&
          !document.querySelector('.apps-view input:checked') &&
          document.querySelectorAll('.protected-item').length === 2
        """))
        js("document.querySelector('.plan-item input').click()")
        js("document.querySelector('.review-buttons .primary').click()")
        expect("uninstall preview", lambda: js("document.querySelector('.checklist h2')?.textContent") == "核对卸载清单")
        js("document.querySelector('.review-buttons .primary').click()")
        native("uninstall second confirmation", lambda c: c.window.attachedSheet() is not None)
        on_main(lambda: window.native.endSheet_returnCode_(window.native.attachedSheet(), NS.NSAlertFirstButtonReturn))
        expect("uninstall rejected", lambda: js("document.body.innerText.includes('未移动任何文件')"))
        assert (app / "Contents/Info.plist").exists()
        js("document.querySelector('.notice button').click()")

        chatgpt = app_bundle(home, "ChatGPT", "com.openai.codex")
        apps = window.data_bridge.library.applications
        apps.verify_codex = lambda path: path == chatgpt
        apps.is_running = lambda key: key == "com.openai.codex"
        click("history")
        click("apps")
        expect("combined bundle found", lambda: js("document.querySelector('.app-row')?.innerText.includes('含 Codex')"))
        js("document.querySelector('.app-row').click()")
        expect("running inventory without controls", lambda: js("""
          document.querySelector('.protected-item')?.innerText.includes('~/.codex') &&
          !document.querySelector('.checklist input') && !!document.querySelector('.uninstall-status button')
        """))
        apps.is_running = lambda _: False
        js("document.querySelector('.uninstall-status button').click()")
        expect("Codex profile available", lambda: js("!!document.querySelector('.sensitive input')"))
        js("document.querySelector('.uninstall-status button').click()")
        expect("standard selection preserves profile", lambda: js("""
          !!document.querySelector('.plan-item input:checked') && !document.querySelector('.sensitive input:checked')
        """))
        js("document.querySelector('.sensitive input').click()")
        js("document.querySelector('.review-buttons .primary').click()")
        expect("Codex profile preview", lambda: js("""
          document.querySelector('.checklist .uninstall-note')?.innerText.includes('移走整个 ~/.codex')
        """))
        js("document.querySelector('.review-buttons .primary').click()")
        native("Codex confirmation", lambda c: c.window.attachedSheet() is not None)

        def has_codex_warning(c):
            views = sheet_views(c)
            labels = " ".join(v.stringValue() for v in views if isinstance(v, NS.NSTextField))
            text = " ".join(v.string() for v in views if isinstance(v, NS.NSTextView) and not v.isEditable())
            return (all(s in labels for s in ("ChatGPT.app", "~/.codex", "登录信息", "工作树", "CLI"))
                    and all(str(p) in text for p in (chatgpt, home / ".codex"))
                    and str(task) not in text)

        native("Codex confirmation lists both paths and personal data warning", has_codex_warning)
        on_main(lambda: window.native.endSheet_returnCode_(window.native.attachedSheet(), NS.NSAlertFirstButtonReturn))
        expect("Codex uninstall rejected", lambda: js("document.body.innerText.includes('未移动任何文件')"))
        assert (chatgpt / "Contents/Info.plist").is_file() and (home / ".codex/config.toml").is_file()
        js("document.querySelector('.notice button').click()")
        if baseline != "solid":
            click("history")
            expect("scan history", lambda: js("!!document.querySelector('.log .file-row')"))
            check_scrolling_search(".log")
        click("disk")
        expect("root drilldown", lambda: js("!!document.querySelector('.entry button:enabled')"))
        js("document.querySelector('.entry .file-row:enabled').click()")
        expect("folder drilldown", lambda: js("!!document.querySelector('.crumbs')"))
        js("document.querySelector('.tab-group button:nth-child(2)').click()")
        expect("largest file", lambda: js("document.querySelector('.entry')?.innerText.includes('rollout-')"))
        expect("risk, size and Finder columns", lambda: js("""
          ['.entry .risk-label', '.entry .file-row > b', '.entry .finder'].every(sel => {
            const cells = [...document.querySelectorAll(sel)].map(el => el.getBoundingClientRect())
            return cells.length > 1 && cells.every(r => r.width > 0 &&
              r.left === cells[0].left && r.right === cells[0].right)
          })
        """))
        if baseline != "solid":
            check_scrolling_search(".entry-list")
        original = DiskIndex.scan

        def pause(catalog):
            catalog.cancel.wait(4)
            return original(catalog)

        with patch.object(DiskIndex, 'scan', pause):
            click("scan")
            native("cancel action", lambda c: c.buttons["scan"].accessibilityLabel() == "取消扫描")
            click("scan")
            native("cancelled", lambda c: not c.state["scanning"])
        expect("previous result", lambda: js("document.querySelector('.entry')?.innerText.includes('rollout-')"))
        js("document.querySelector('.tab-group button:nth-child(3)').click()")
        expect("baseline on disk trends", lambda: js("document.querySelector('.baseline')?.textContent.includes('已建立基线')"))
        expect("back to chart", lambda: js("!!document.querySelector('.source-row')"))
        js("document.querySelector('.source-row').click()")
        native("state from web content", lambda c: c.selected == "sessions")
        expect("growth links to source", lambda: js("""document.querySelector('[aria-label="会话来源"]')?.value""") == "codex")
        on_main(lambda: window.native.setContentSize_((760, 580)))
        native("controls at minimum size", lambda c: toolbar_aligned(c)
               and flush_sidebar(c) and c.web.frame().size.height == 580)
        expect("narrow document", lambda: js("innerWidth === 544 && innerHeight === 580"))
        for key, (name, _) in PAGES.items():
            click(key)
            native(f"{name} sidebar selection", lambda c: c.selected == key and flush_sidebar(c))
            expect(name, lambda: js("document.querySelector('h1').textContent") == name and js("""
              (() => {
                const area = document.querySelector('.workspace')
                const h = area.querySelector('h1').getBoundingClientRect()
                return h.left === 24 && Math.abs(h.top + h.height / 2 - 34) < .5 &&
                  area.scrollWidth <= area.clientWidth &&
                  Array.from(area.querySelectorAll('button,select,.status,h2')).every(el => {
                    const r = el.getBoundingClientRect()
                    if (!r.width) return true
                    if (r.left < 0 || r.right > innerWidth + .5) return false
                    const shadow = el.querySelector(':scope > canvas[aria-hidden=true]')
                    if (!shadow || !el.matches('button[data-glass-host]')) return el.scrollWidth <= el.clientWidth + 2
                    // The glass canvas includes the shadow outside the button.
                    // Check every visible label and icon against the hit area.
                    if (getComputedStyle(shadow).pointerEvents !== 'none') return false
                    const range = document.createRange()
                    return [...el.childNodes].every(node => {
                      if (node === shadow || node.nodeType === Node.COMMENT_NODE) return true
                      range.selectNodeContents(node)
                      const boxes = node instanceof Element ? [node.getBoundingClientRect()] : [...range.getClientRects()]
                      return boxes.every(b => !b.width || (b.left >= r.left - .5 && b.right <= r.right + .5))
                    })
                  })
              })()
            """))
        assert calls.read_text().splitlines() == ["codex"]
        click("sessions")
        test_background()
        native("no native safe action on sessions", lambda c: c.buttons["quick"].isHidden())
        click("plan")
        native("one click available again", lambda c: c.buttons["quick"].isEnabled())
        expect("minimum window alignment", quick_aligned)
        js("document.querySelectorAll('.plan-tabs [role=radio], .plan-tabs button')[2].click()")
        expect("visible risk review", lambda: js("document.querySelector('.risk-list').offsetHeight > 0"))
        js("document.querySelector('.tier-protected .risk-header').click()")
        expect("read-only retained files", lambda: js("!!document.querySelector('.retained-row')"))
        js("document.querySelector('.workspace').scrollTop = 190")
        expect("scroll before checking native control", lambda: js("document.querySelector('.workspace').scrollTop > 50"))
        expect("sticky safe action aligned", quick_aligned)

        verify_quick()
        assert calls.read_text().splitlines() == ["codex"]
        print(baseline, len(checks), "checks passed")

    def verify_quick():
        # Exercise the real native bridge. The substitute mover can only rename
        # the single synthetic cache file to another path in the disposable home.
        def move(path, _):
            assert path == home / CACHE
            target = home / "test-trash"
            path.rename(target)
            return "moved", "已核对", str(target)

        def mover(plan, selected, record):
            execute(plan, selected, record, checker=lambda _: set(), move=move)

        window.data_bridge.library.mover = mover
        ticket = on_main(lambda: window.chrome.state["quick"])
        js("""(() => {
          window.quickEvents = 0
          window.addEventListener('agentdisk:chrome', event => {
            if (event.detail?.quickGrant) window.quickEvents++
          })
          window.addEventListener('agentdisk:data', event => {
            if (event.detail.request === 777777) window.denied = !!event.detail.error
          })
          window.webkit.messageHandlers.agentDiskData.postMessage(JSON.stringify({
            secret: document.getElementById('agentdisk-app').dataset.channel, op: 'cleanSafe',
            request: 777777, args: { ticket: '%s', grant: 'forged' }
          }))
        })()""" % ticket)
        expect("script cannot authorize a safe action", lambda: js("!!window.denied"))
        assert (home / CACHE).is_file()
        def rapid_clicks():
            button = window.chrome.buttons["quick"]
            button.performClick_(None)
            button.performClick_(None)

        on_main(rapid_clicks)
        expect("direct result", lambda: js("document.querySelector('.cleanup-result')?.innerText.includes('已移入废纸篓 1 项')"))
        native("no second dialog and no stale action", lambda c: c.buttons["quick"].isHidden()
               and not c.state["scanning"] and c.window.attachedSheet() is None and c.grant is None)
        assert js("window.quickEvents") == 1
        assert (home / "test-trash").exists() and not (home / CACHE).exists()
        assert (home / ROTATION).exists() and (task / "work/notes.md").exists()

    scans = []

    def verify_startup():
        native("cache ready while indexing", lambda c: c.ready and c.state["scanning"]
               and not c.buttons["quick"].isHidden() and c.buttons["quick"].isEnabled())
        expect("first index is incomplete", lambda: len(scans) == 1 and js("""
          !!document.querySelector('.startup') && !document.querySelector('.risk-header, .analysis-line')
        """))
        expect("early button aligned", quick_aligned)
        verify_quick()
        expect("rescan after one click", lambda: len(scans) == 2 and js("""
          document.querySelectorAll('.risk-header').length === 4 &&
          document.querySelector('.tier-safe .risk-header').disabled &&
          !document.querySelector('.notice')
        """))
        assert scans[0].cancel.is_set() and not calls.exists()
        print("cold start", len(checks), "checks passed")

    def verify_sessions():
        def answer(code):
            on_main(lambda: window.native.endSheet_returnCode_(window.native.attachedSheet(), code))

        def move(path, _):
            assert path == code
            destination = home / "test-conversation-bin"
            path.rename(destination)
            return "moved", "已核对", str(destination)

        def mover(review, selected, record):
            assert review.kind == "session" and len(selected) == 1
            execute_targets(review, selected, record, check_idle=lambda path: path == code, move=move)

        expect("scan finished", lambda: js("!!document.querySelector('.plan-tabs')"))
        on_main(lambda: window.native.orderOut_(None))
        expect("hidden while indexing", lambda: js("document.hidden"))
        click("sessions")
        library = window.data_bridge.library
        library.target_mover = mover
        expect("automatic agent name", lambda: js("document.querySelector('.inspector h2')?.innerText") == "商城登录故障排查")
        expect("largest sessions first", lambda: js("document.querySelector('[aria-label=会话排序]').value") == "size")
        native("no title sheet", lambda c: c.window.attachedSheet() is None)
        expect("two real dates", lambda: js("document.querySelectorAll('.session-dates time').length === 2"))
        expect("real activity", lambda: js("document.querySelector('.session-dates div:last-child time').dateTime"
                                            " === new Date(1788430222000).toISOString()"))
        expect("no per-thread prompt", lambda: js("!document.querySelector('.session-title-action,.brief-one')"))
        assert not library.catalog.briefs
        on_main(lambda: window.native.orderFrontRegardless())
        time.sleep(.2)
        if js("document.hidden"):
            # On a fully occluded desktop WebKit cannot transition to foreground.
            # Simulate just this visibility event in the disposable test window.
            print("WKWebView occluded, simulating foreground visibility")
            js("""(() => {
              Object.defineProperty(document, 'hidden', {configurable: true, value: false})
              document.dispatchEvent(new Event('visibilitychange'))
            })()""")
        expect("visible detail", lambda: js("!document.hidden"))
        expect("extracted locally", lambda: js("document.querySelector('.session-brief')?.innerText.includes('尚未完成真机验证')"))
        assert len(library.catalog.briefs) == 1 and not calls.exists()
        js("document.querySelector('.excerpt-toggle input').click()")
        expect("no excerpts when off", lambda: js("!document.querySelector('.session-brief')") and not library.catalog.briefs)
        expect("title retained", lambda: js("document.querySelector('.inspector h2').innerText") == "商城登录故障排查")
        js("document.querySelector('.excerpt-toggle input').click()")
        expect("automatic when enabled", lambda: js("document.querySelector('.session-brief')?.innerText.includes('弱网测试')"))
        assert len(library.catalog.briefs) == 1 and not calls.exists()
        js("document.querySelector('.record-remove').click()")
        native("deletion is independent", lambda c: c.window.attachedSheet() is not None and code.exists())
        answer(NS.NSAlertFirstButtonReturn)
        expect("record kept", lambda: js("document.body.innerText.includes('未移动任何文件')"))
        assert code.is_file() and index.is_file()
        js("document.querySelector('.record-remove').click()")
        native("fresh approval", lambda c: c.window.attachedSheet() is not None)
        answer(NS.NSAlertSecondButtonReturn)
        expect("record moved", lambda: js("document.querySelector('.cleanup-result')?.innerText.includes('已移入废纸篓 1 项')"))
        expect("next native name", lambda: js("document.querySelectorAll('.pick').length === 1 && "
                                                "document.querySelector('.inspector h2')?.innerText === '季度销售汇总'"))
        expect("no stale text", lambda: js("document.querySelector('.session-brief')?.innerText.includes('原始数据未改动') && "
                                           "!document.body.innerText.includes('弱网测试')"))
        assert claude.is_file() and index.is_file() and not code.exists() and not calls.exists()
        assert (home / "test-conversation-bin").is_file()
        print("session overview", len(checks), "checks passed")

    def verify_media():
        def answer(code):
            on_main(lambda: window.native.endSheet_returnCode_(window.native.attachedSheet(), code))

        def move(path, _):
            assert path == copy and original.is_file()
            destination = home / "test-media-trash"
            path.rename(destination)
            return "moved", "已核对", str(destination)

        def mover(review, selected, record):
            assert review.kind == "duplicates" and len(selected) == 1
            execute_targets(review, selected, record, check_idle=lambda path: path == copy, move=move)

        expect("metadata first", lambda: js("!!document.querySelector('[data-action=media] button')"))
        window.data_bridge.library.target_mover = mover
        native("no automatic content access", lambda c: c.window.attachedSheet() is None)
        js("document.querySelector('[data-action=media] button').click()")
        native("separate consent before reading", lambda c: c.window.attachedSheet() is not None and
               c.buttons["quick"].isHidden())
        answer(NS.NSAlertFirstButtonReturn)
        expect("declining does not compare", lambda: js("""
          !document.querySelector('.media-group') && !!document.querySelector('.compare-progress .inspect-button')
        """))
        assert window.data_bridge.library.comparison is None
        js("document.querySelector('.compare-progress .inspect-button').click()")
        native("retry asks again", lambda c: c.window.attachedSheet() is not None)
        answer(NS.NSAlertSecondButtonReturn)
        expect("one group", lambda: js("document.querySelectorAll('.media-group').length") == 1)
        js("document.querySelector('.media-group summary').click()")
        expect("only one selectable working file", lambda: js("""
          document.querySelectorAll('.media-file input').length === 1 &&
          !document.querySelector('.media-file input:checked') &&
          document.querySelector('.media-file').innerText.includes('outputs/final.mp4') &&
          document.querySelector('.media-file input')?.closest('label').querySelector('small').innerText.includes('work/film.mp4')
        """))
        js("document.querySelector('.media-file input').click()")
        expect("selected one", lambda: js("!!document.querySelector('.review-buttons .primary')"))
        js("document.querySelector('.review-buttons .primary').click()")
        native("separate approval before moving", lambda c: c.window.attachedSheet() is not None)
        assert copy.is_file() and original.is_file()
        answer(NS.NSAlertFirstButtonReturn)
        expect("declining retains the copy", lambda: js("!!document.querySelector('.notice')"))
        assert copy.is_file() and original.is_file()
        js("document.querySelector('.review-buttons .primary').click()")
        native("second approval", lambda c: c.window.attachedSheet() is not None)
        answer(NS.NSAlertSecondButtonReturn)
        expect("one synthetic move", lambda: js("document.querySelector('.cleanup-result')?.innerText.includes('已移入废纸篓 1 项')"))
        assert original.is_file() and not copy.exists() and (home / "test-media-trash").is_file()
        assert (home / CACHE).exists() and not calls.exists()
        print("media review", len(checks), "checks passed")

    def verify_pictures():
        def answer(code):
            on_main(lambda: window.native.endSheet_returnCode_(window.native.attachedSheet(), code))

        def move(path, _):
            assert path.parent == recent / "work/frames"
            destination = home / "test-trash" / path.name
            destination.parent.mkdir(exist_ok=True)
            path.rename(destination)
            return "moved", "已核对", str(destination)

        def mover(review, selected, record):
            assert review.kind == "frames" and len(selected) == 64
            execute_targets(review, selected, record, check_idle=lambda path: path.is_relative_to(home), move=move)

        def sheet_contains(c, title, text):
            if not c.window.attachedSheet():
                return False
            views = [c.window.attachedSheet().contentView()]
            for view in views:
                views.extend(view.subviews())
            return (any(title in v.stringValue() for v in views if isinstance(v, NS.NSTextField))
                    and any(text in v.string() and str(recent / "outputs") not in v.string()
                            for v in views if isinstance(v, NS.NSTextView) and not v.isEditable()))

        expect("picture suggestions", lambda: js("!!document.querySelector('[data-action=frames] button')"))
        window.data_bridge.library.target_mover = mover
        assert window.data_bridge.library.pictures is None
        js("document.querySelector('[data-action=frames] button').click()")
        expect("ImageIO PGM samples visible", lambda: js("""
          document.querySelectorAll('.picture-sample img').length === 3 &&
          [...document.querySelectorAll('.picture-sample img')].every(i=>i.naturalWidth>0)
        """))
        native("no automatic cache action in review", lambda c: c.buttons["quick"].isHidden())
        expect("focused picture view", lambda: js("!document.querySelector('.overview,.plan-tabs')"))
        expect("no preselected images", lambda: js("""
          !document.querySelector('.picture-choice input:checked') &&
          document.querySelector('.picture-choice')?.innerText.includes('近期任务')
        """))
        js("document.querySelector('.frame-browse').click()")
        expect("first twelve frames", lambda: js("""
          document.querySelectorAll('.frame-grid img').length === 12 &&
          [...document.querySelectorAll('.frame-grid img')].every(i => i.naturalWidth > 0)
        """))
        js("document.querySelector('.frame-pages button:last-child').click()")
        expect("next twelve frames", lambda: js("""
          document.querySelector('.frame-grid span')?.innerText === '13' &&
          document.querySelectorAll('.frame-grid img').length === 12
        """))
        js("document.querySelector('.frame-grid button:nth-child(7)').click()")
        expect("selected thumbnail opens at its index", lambda: js("""
          document.querySelector('dialog[open] img')?.alt === 'clip_0019_v2.pgm'
        """))
        js("document.querySelector('dialog').close()")
        native("returned to thumbnails", lambda c: not c.state["modal"])
        js("document.querySelector('.frame-toolbar button').click()")
        expect("samples retained with no selection", lambda: js("""
          document.querySelectorAll('.sample-strip img').length === 3 &&
          !document.querySelector('.picture-choice input:checked')
        """))
        js("document.querySelector('.picture-sample').click()")
        expect("larger preview", lambda: js("document.querySelector('dialog[open] img')?.naturalWidth > 0"))
        native("toolbar does not cover preview", lambda c: c.actions.isHidden() and c.state["modal"])
        js("document.querySelector('dialog').close(); document.querySelector('.picture-choice input').click()")
        expect("group selected", lambda: js("!!document.querySelector('.review-buttons .primary')"))
        js("document.querySelector('.review-buttons .primary').click()")
        native("exact group and paths", lambda c: sheet_contains(c, "64 张连续图片", "clip_0064_v2.pgm"))
        answer(NS.NSAlertFirstButtonReturn)
        expect("cancel group", lambda: js("!!document.querySelector('.notice')"))
        assert len(list((recent / "work/frames").iterdir())) == 64
        js("document.querySelector('.review-buttons .primary').click()")
        native("requires fresh consent", lambda c: sheet_contains(c, "64 张连续图片", "clip_0001_v2.pgm"))
        answer(NS.NSAlertSecondButtonReturn)
        expect("synthetic group moved", lambda: js("document.querySelector('.cleanup-result')?.innerText.includes('已移入废纸篓 64 项')"))
        assert len(list((home / "test-trash").iterdir())) == 64
        assert (recent / "work/shared.png").samefile(recent / "outputs/export.png")
        assert len(list((recent / "tmp").glob("*.pgm"))) == 36
        expect("rescan", lambda: js("!!document.querySelector('[data-action=generated] button')"))
        js("document.querySelector('[data-action=generated] button').click()")
        expect("generated PNG thumbnails", lambda: js("""
          document.querySelectorAll('.generated-gallery img').length === 12 &&
          [...document.querySelectorAll('.generated-gallery img')].every(i=>i.naturalWidth>0)
        """))
        on_main(lambda: window.native.setContentSize_(NS.NSMakeSize(760, 580)))
        expect("checkbox visible at minimum window size", lambda: js("""
          window.innerHeight <= 580 && !document.querySelector('.cleanup-result') &&
          document.querySelector('.picture-choice input').getBoundingClientRect().bottom <
            document.querySelector('.review-buttons').getBoundingClientRect().top
        """))
        js("document.querySelector('.picture-choice input').click()")
        expect("one original selected", lambda: js("!!document.querySelector('.review-buttons .primary')"))
        js("document.querySelector('.review-buttons .primary').click()")
        native("original warning", lambda c: sheet_contains(c, "1 张生成原图", "draft-0.png"))
        answer(NS.NSAlertFirstButtonReturn)
        expect("cancel original", lambda: js("!!document.querySelector('.notice')"))
        assert len(list((home / ".codex/generated_images").glob("*/*.png"))) == 14
        assert (home / CACHE).exists() and not calls.exists()
        print("picture review", len(checks), "checks passed")

    def verify_disk():
        target = home / "Downloads/海报编辑器.dmg"
        trash = home / ".Trash"

        def answer(code):
            on_main(lambda: window.native.endSheet_returnCode_(window.native.attachedSheet(), code))

        def move(path, _):
            assert path == target or path.parent == home / "Library/Caches/PhotoDesk/Thumbnails"
            trash.mkdir(exist_ok=True)
            destination = trash / path.name
            path.rename(destination)
            return "moved", "已核对", str(destination)

        def mover(review, selected, record):
            assert review.kind == "disk" and len(selected) in (1, 62)
            execute_targets(review, selected, record, check_idle=lambda p: p.is_relative_to(home), move=move)

        def approved_paths(chrome, paths):
            if not chrome.window.attachedSheet():
                return False
            views = [chrome.window.attachedSheet().contentView()]
            for view in views:
                views.extend(view.subviews())
            title = f"{len(paths)} 个磁盘文件"
            return (any(title in v.stringValue() for v in views if isinstance(v, NS.NSTextField))
                    and any(set(v.string().split("\n\n")) == {str(path) for path in paths}
                            for v in views if isinstance(v, NS.NSTextView) and not v.isEditable()))

        expect("scan entry", lambda: js("!!document.querySelector('.volume-invite button:enabled')"))
        library = window.data_bridge.library
        assert library.disk is None and library.disk_root == home
        library.target_mover = mover
        js("document.querySelector('.volume-invite button').click()")
        expect("real disk breakdown", lambda: js("document.querySelector('[data-area=downloads]')?.innerText.includes('3.07 MiB')"))
        native("whole disk toolbar", lambda c: c.buttons["scan"].accessibilityLabel() == "扫描整盘"
               and c.buttons["quick"].isHidden())
        previous = library.disk
        original = DiskIndex.scan

        def wait_for_cancellation(index):
            index.cancel.wait(10)
            return original(index)

        with patch.object(DiskIndex, "scan", wait_for_cancellation):
            click("scan")
            expect("progress visible", lambda: js("!!document.querySelector('.volume-scanning')"))
            native("native cancel", lambda c: c.buttons["scan"].accessibilityLabel() == "取消扫描")
            click("history")
            expect("other pages not blocked by walk", lambda: js("!!document.querySelector('.log .file-row')"))
            click("scan")
            native("inventory cancelled", lambda c: not c.state["scanning"])
            assert library.disk is previous
        click("disk")
        expect("previous distribution preserved", lambda: js("!!document.querySelector('[data-area=downloads]')"))
        js("document.querySelector('.notice button')?.click();document.querySelector('[data-area=downloads]').click()")
        expect("personal files only", lambda: js("""
            document.querySelectorAll('.volume-check input').length === 2 &&
            !document.querySelector('.volume-check input:checked') && !!document.querySelector('.volume-main .protection')
        """))
        js("document.querySelector('.volume-check input').click()")
        expect("no action before review", lambda: js("document.querySelector('.volume-actions')?.innerText.includes('3 MiB')"))
        js("document.querySelector('.volume-actions .primary').click()")
        native("only selected installer in system sheet", lambda c: approved_paths(c, [target]))
        answer(NS.NSAlertFirstButtonReturn)
        expect("decline keeps the selection", lambda: js("!!document.querySelector('.notice') && !!document.querySelector('.volume-check input:checked')"))
        assert target.is_file()
        js("document.querySelector('.volume-actions .primary').click()")
        native("second confirmation required", lambda c: approved_paths(c, [target]))
        answer(NS.NSAlertSecondButtonReturn)
        expect("one move and list updated", lambda: js("""
            document.querySelector('.cleanup-result')?.innerText.includes('已移入废纸篓 1 项') &&
            !document.querySelector('.volume-list')?.innerText.includes('海报编辑器')
        """))
        assert not target.exists() and (trash / target.name).is_file()
        js("document.querySelector('.cleanup-result .close').click();document.querySelector('.volume-tabs .tab-group button:nth-child(2)').click()")
        expect("disk topics", lambda: js("!!document.querySelector('[data-topic=cache]')"))
        js("document.querySelector('[data-topic=cache]').click()")
        expect("cache by app", lambda: js("document.querySelector('.volume-main')?.innerText.includes('PhotoDesk')"))
        js("document.querySelector('.volume-main').click()")
        expect("paginated files", lambda: js("document.querySelectorAll('.volume-check input').length === 50"))
        on_main(lambda: window.native.setContentSize_(NS.NSMakeSize(760, 580)))
        expect("list and buttons fit small window", lambda: js("""
          (() => {
            const box = s => document.querySelector(s).getBoundingClientRect()
            return window.innerHeight <= 580 && box('.volume-list').bottom <= box('.pager').top + 1 &&
              box('.pager').bottom <= box('.volume-actions').top + 1 &&
              box('.volume-actions').bottom <= box('.status').top + 1 &&
              document.querySelector('.volume-view').scrollWidth <= document.querySelector('.volume-view').clientWidth
          })()
        """))
        items = list((home / "Library/Caches/PhotoDesk/Thumbnails").iterdir())
        assert len(items) == 62
        js("document.querySelector('.volume-actions .primary').click()")
        native("exact cache list across pages", lambda c: approved_paths(c, items))
        answer(NS.NSAlertSecondButtonReturn)
        expect("all selected pages verified", lambda: js("document.querySelector('.cleanup-result')?.innerText.includes('已移入废纸篓 62 项')"))
        assert (home / "Library/Caches/PhotoDesk/写入中.bin").is_file()
        assert (home / "Library/Caches/PhotoDesk/账户.sqlite").is_file()
        assert (task / "outputs/booklet.pdf").is_file() and (home / CACHE).is_file()
        assert not calls.exists() and library.disk is previous
        assert len(list(trash.iterdir())) == 63
        print("startup disk", len(checks), "checks passed")

    def verify_workspace():
        def press(selector):
            expect(selector, lambda: js(f"!!document.querySelector('{selector}')?.matches(':enabled')"))
            js(f"document.querySelector('{selector}').click()")

        def move(path, meta):
            assert path.is_relative_to(home) and os.path.samestat(path.lstat(), meta)
            dest = home / "simulated" / path.name
            dest.parent.mkdir(exist_ok=True)
            path.rename(dest)
            return "moved", "仅测试", str(dest)

        def approved_paths(chrome, expected, phrase):
            sheet = chrome.window.attachedSheet()
            if not sheet:
                return False
            views = [sheet.contentView()]
            for view in views:
                views.extend(view.subviews())
            return (any(phrase in v.stringValue() for v in views if isinstance(v, NS.NSTextField))
                    and any(v.string() == str(expected) for v in views
                            if isinstance(v, NS.NSTextView) and not v.isEditable()))

        def handoff(expected, phrase, accept):
            expect("no preselection", lambda: js("!!document.querySelector('.checklist input:not(:checked)')"))
            press(".checklist input")
            press(".checklist .primary")
            expect("local preview", lambda: js("!!document.querySelector('.checklist .neutral')"))
            press(".checklist .primary")
            native("native sheet scope", lambda c: approved_paths(c, expected, phrase))
            assert expected.exists()
            answer = NS.NSAlertSecondButtonReturn if accept else NS.NSAlertFirstButtonReturn
            on_main(lambda: window.native.endSheet_returnCode_(window.native.attachedSheet(), answer))
            if accept:
                expect("receipt", lambda: js("document.querySelector('.cleanup-result')?.innerText.includes('已移入废纸篓 1 项')"))
                assert not expected.exists()
            else:
                expect("cancelled", lambda: js("document.body.innerText.includes('未移动任何文件')"))
                assert expected.exists()

        expect("workspace boot", lambda: js("!!document.querySelector('.home-tools')"))
        positions = """['.overview','.home-tools','.volume-shortcut','.plan-tabs','.review-heading select']
          .map(s => document.querySelector(s)?.getBoundingClientRect().top ?? -1).join(',')"""
        initial = js(positions)
        assert "-1" not in initial
        for index, selector in [(1, ".space-usage"), (2, ".risk-list"), (0, ".suggestions")]:
            js(f"document.querySelectorAll('.plan-tabs [role=radio], .plan-tabs button')[{index}].click()")
            expect("home tab " + selector, lambda: js(f"!!document.querySelector('{selector}')?.offsetHeight"))
            assert js(positions) == initial
        bridge = window.data_bridge
        assert not bridge.watcher.stream and bridge.library.home == home
        bridge.library.target_mover = lambda review, selected, record: execute_targets(
            review, selected, record, check_idle=lambda _: True, move=move)
        click("settings")
        press('.settings-sheet input[type=checkbox]:not([role])')
        native("local watcher started", lambda _: bridge.watcher.stream is not None)
        press(".settings-sheet .close")
        press(".change-title")
        expect("baseline", lambda: js("document.querySelector('.growth-panel')?.innerText.includes('已开启跟踪')"
                                     " && !document.querySelector('.growth-panel').innerText.includes('已测量 0 ')"))
        put(home, "Downloads/change.dat", b"a" * 8192)
        expect("live change", lambda: js("document.querySelector('.growth-panel')?.innerText.includes('下载')"), timeout=20)
        click("settings")
        press('.settings-sheet input[type=checkbox]:not([role])')
        native("local watcher stopped", lambda _: bridge.watcher.stream is None and not bridge.watcher.keys)
        press(".settings-sheet .close")
        press(".goal-toggle")
        expect("capacity plan", lambda: js("document.querySelector('.goal-body')?.innerText.includes('暂时不用的开发项目')"))
        addition = home / "Projects/后来新增的服务"
        put(addition, "go.mod")
        with patch("App.projects.DISCOVERY_SLICE", 0):
            click("projects")
            expect("automatic refresh after a cached goal list", lambda: js("""
              document.querySelectorAll('.project-entry').length === 4 &&
              document.querySelector('.projects-view').innerText.includes('后来新增的服务') &&
              !document.querySelector('.projects-view [role=status]')
            """))
        click("plan")
        addition.rename(home / "outside-project-bases")
        click("projects")
        expect("revisit drops missing projects", lambda: js("""
          document.querySelectorAll('.project-entry').length === 3 &&
          !document.querySelector('.projects-view').innerText.includes('后来新增的服务')
        """))
        picked = home / "Sandbox/Tools"
        put(picked, "Demo/UI/package.json", b"{}")
        put(picked, "Demo/App/go.mod")

        class FixturePanel:
            def beginSheetModalForWindow_completionHandler_(self, parent, answer):
                assert parent == window.native
                self.finish = answer

            def URL(self):
                return NS.NSURL.fileURLWithPath_(str(picked))

        for answer in (NS.NSModalResponseCancel, NS.NSModalResponseOK):
            panel = FixturePanel()
            with patch("App.bridge.project_panel", return_value=panel):
                press(".project-toolbar .project-tools .link-button")
                native("project picker is attached", lambda _: bridge.picker is panel and hasattr(panel, "finish"))
                on_main(lambda: panel.finish(answer))
                native("project picker dismissed", lambda _: bridge.picker is None)
                expect("picker completion", lambda: js("!!document.querySelector('.project-toolbar .link-button:enabled')"))
                count = 3 if answer == NS.NSModalResponseCancel else 2
                expect("selection result", lambda: js(f"document.querySelectorAll('.project-entry').length === {count}"))
        expect("remembered project location", lambda: js("!!document.querySelector('.project-locations')"))
        js("document.querySelector('.project-locations summary').click()")
        press(".project-locations button")
        expect("forget project location", lambda: js("!document.querySelector('.project-locations')"))
        assert (picked / "Demo/UI/package.json").is_file()
        press(".project-entry .inspect-button")
        dependency = home / "Projects/海报编辑器/node_modules"
        handoff(dependency, "选中的项目依赖", False)
        click("apps")
        expect("automatic application sizes", lambda: js("""
          document.querySelectorAll('.app-size[data-ready=true]').length > 0 &&
          !document.querySelector('.app-related')
        """))
        press(".apps-view .project-tools .link-button")
        expect("separate application sizes", lambda: js("document.querySelector('.app-row')?.innerText.includes('关联')"))
        click("projects")
        press(".project-toolbar .tab-group button:nth-child(3)")
        press(".project-entry .inspect-button")
        job = next((home / "Library/Application Support/AgentDisk/Workspaces").iterdir())
        handoff(job / "work/draft.png", "选中的临时文件", True)
        assert (job / "outputs/demo.pdf").exists() and dependency.is_dir()
        expect("target survived refresh", lambda: js("document.querySelector('.goal-summary')?.innerText.includes('累计移入')"))
        assert not calls.exists()
        print("workspace", len(checks), "checks passed")

    def tests():
        try:
            if workspace:
                if not window.events.loaded.wait(20):
                    raise RuntimeError("Preview did not load")
                verify_workspace()
            elif disk:
                if not window.events.loaded.wait(20):
                    raise RuntimeError("Preview did not load")
                verify_disk()
            elif pictures:
                if not window.events.loaded.wait(20):
                    raise RuntimeError("Preview did not load")
                verify_pictures()
            elif records:
                if not window.events.loaded.wait(20):
                    raise RuntimeError("Preview did not load")
                verify_sessions()
            elif media:
                if not window.events.loaded.wait(20):
                    raise RuntimeError("Preview did not load")
                verify_media()
            elif startup:
                if not window.events.loaded.wait(20):
                    raise RuntimeError("Preview did not load")
                verify_startup()
            else:
                verify()
            finished.set_result(True)
        except Exception as exc:
            finished.set_exception(exc)
        finally:
            window.destroy()

    original_scan = Catalog.scan

    def hold_first_scan(catalog):
        scans.append(catalog)
        if len(scans) == 1:
            catalog.cancel.wait(15)
        return original_scan(catalog)

    try:
        if startup:
            with patch.object(Catalog, "scan", hold_first_scan):
                webview.start(tests, gui="cocoa")
        else:
            webview.start(tests, gui="cocoa")
        finished.result(timeout=3)
        assert window.status.item is window.status.timer is window.status.monitor is None
    finally:
        if hasattr(window, "data_bridge"):
            window.data_bridge.closing_(None)
            window.data_bridge.worker.shutdown(wait=True)
            window.data_bridge.disk_worker.shutdown(wait=True)
            window.data_bridge.agent_worker.shutdown(wait=True)
        preferences.removePersistentDomainForName_(suite)
        temp.cleanup()


if __name__ == "__main__":
    main(startup="--startup" in sys.argv, media="--media" in sys.argv, records="--sessions" in sys.argv,
         pictures="--pictures" in sys.argv, disk="--disk" in sys.argv, workspace="--workspace" in sys.argv)
