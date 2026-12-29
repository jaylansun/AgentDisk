"""A single translucent sidebar and flat AppKit controls."""

import AppKit as NS


STRETCH = NS.NSViewWidthSizable | NS.NSViewHeightSizable


def sidebar_ink(appearance):
    # Keep the active item readable over a bright wallpaper in either theme.
    if appearance.bestMatchFromAppearancesWithNames_(
            [NS.NSAppearanceNameAqua, NS.NSAppearanceNameDarkAqua]) == NS.NSAppearanceNameDarkAqua:
        return NS.NSColor.whiteColor()
    return NS.NSColor.controlAccentColor().blendedColorWithFraction_ofColor_(.27, NS.NSColor.blackColor())


def material_mode(opaque, workspace):
    if (opaque or workspace.accessibilityDisplayShouldReduceTransparency()
            or workspace.accessibilityDisplayShouldIncreaseContrast()):
        return "solid"
    return "vibrancy"


def _box(frame, color, radius=0):
    box = NS.NSBox.alloc().initWithFrame_(frame)
    box.setBoxType_(NS.NSBoxCustom)
    box.setBorderWidth_(0)
    box.setContentViewMargins_((0, 0))
    box.setCornerRadius_(radius)
    box.setFillColor_(color)
    return box


def _wrap(view, content):
    content.setFrame_(view.bounds())
    content.setAutoresizingMask_(STRETCH)
    view.addSubview_(content)
    return view


def sidebar(content, mode):
    if mode == "vibrancy":
        view = NS.NSVisualEffectView.alloc().initWithFrame_(content.frame())
        view.setMaterial_(NS.NSVisualEffectMaterialSidebar)
        view.setBlendingMode_(NS.NSVisualEffectBlendingModeBehindWindow)
        view.setState_(NS.NSVisualEffectStateActive)
    else:
        view = _box(content.frame(), NS.NSColor.windowBackgroundColor())
    return _wrap(view, content)


def sidebar_selection(frame):
    return _box(frame, NS.NSColor.controlAccentColor().colorWithAlphaComponent_(.14), 9)


def toolbar_control(button):
    return _wrap(_box(button.frame(), NS.NSColor.windowBackgroundColor(), 10), button)
