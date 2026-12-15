"""Run the built document in the same Cocoa WebView as the macOS preview."""

import sys
from pathlib import Path

import webview

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from App.preview import WINDOW_BUTTONS, create_preview


def main():
    checks = {}
    window = create_preview(focus=False)

    def native_ready(window):
        checks["native controls"] = all(
            not window.native.standardWindowButton_(button).isHidden()
            for button in WINDOW_BUTTONS
        )
        checks["shadow"] = bool(window.native.hasShadow())

    def check_document():
        try:
            if not window.events.loaded.wait(20):
                raise RuntimeError("Timed out loading preview")
            checks.update(window.evaluate_js("""
              (() => {
                const node = s => document.querySelector(s)
                const rail = node('.side')
                const result = {
                  'mac layout': !!node('.desktop') && !node('.lights'),
                  'glass': getComputedStyle(rail).backgroundColor !== 'rgba(0, 0, 0, 0)',
                  'drag region': !!node('.toolbar.pywebview-drag-region'),
                  'no horizontal overflow': document.documentElement.scrollWidth <= innerWidth,
                  'offline': performance.getEntriesByType('resource').length === 0,
                  'chart': node('.ring-label strong').textContent === '75%'
                }
                node('.source-row').click()
                return result
              })()
            """))
            checks["session view"] = window.evaluate_js(
                "document.querySelector('.inspector h2')?.textContent"
            ) == "视频课程剪辑"
        finally:
            window.destroy()

    window.events.before_show += native_ready
    webview.start(check_document, gui="cocoa")
    print(checks)
    if len(checks) != 9 or not all(checks.values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
