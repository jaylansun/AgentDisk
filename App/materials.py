"""AppKit materials for view trees that actually own the controls they display."""

import AppKit as NS
import Quartz


STRETCH = NS.NSViewWidthSizable | NS.NSViewHeightSizable


def glass_class():
    # PyInstaller and the development interpreter can run against an older SDK.
    # Resolve only public AppKit classes and selectors on the running OS.
    if not NS.NSProcessInfo.processInfo().isOperatingSystemAtLeastVersion_((26, 0, 0)):
        return None
    cls = NS.NSClassFromString("NSGlassEffectView")
    if cls and all(cls.instancesRespondToSelector_(name) for name in (
        "setContentView:", "setCornerRadius:",
    )):
        return cls
    return None


def material_mode(opaque, workspace):
    if (opaque or workspace.accessibilityDisplayShouldReduceTransparency()
            or workspace.accessibilityDisplayShouldIncreaseContrast()):
        return "solid"
    return "liquid" if glass_class() else "vibrancy"


def host_content(host, content):
    # NSGlassEffectView and NSGlassEffectContainerView constrain their own
    # content. Placing an unrelated view on top would bypass AppKit's treatment.
    content.setTranslatesAutoresizingMaskIntoConstraints_(False)
    host.setContentView_(content)
    return host


def surface(content, mode, *, sidebar=False):
    frame = content.frame()
    radius = 19 if sidebar else frame.size.height / 2
    if mode == "liquid":
        effect = glass_class().alloc().initWithFrame_(frame)
        effect.setCornerRadius_(radius)
        return host_content(effect, content)

    if mode == "vibrancy":
        effect = NS.NSVisualEffectView.alloc().initWithFrame_(frame)
        # Sidebar samples the actual desktop. The floating controls sample
        # our own scrolling document, never other windows through the document.
        effect.setMaterial_(NS.NSVisualEffectMaterialSidebar if sidebar
                            else NS.NSVisualEffectMaterialPopover)
        effect.setBlendingMode_(NS.NSVisualEffectBlendingModeBehindWindow if sidebar
                                else NS.NSVisualEffectBlendingModeWithinWindow)
        effect.setState_(NS.NSVisualEffectStateActive)
        if sidebar:
            # Only the legacy blur layer transmits extra light. Keep the
            # controls at full opacity even on a contrasting desktop.
            rail = NS.NSView.alloc().initWithFrame_(frame)
            effect.setFrame_(rail.bounds())
            effect.setAutoresizingMask_(STRETCH)
            effect.setAlphaValue_(0.9)
            rail.addSubview_(effect)
            content.setFrame_(rail.bounds())
            content.setAutoresizingMask_(STRETCH)
            rail.addSubview_(content)
            return rail
    else:
        effect = NS.NSBox.alloc().initWithFrame_(frame)
        effect.setBoxType_(NS.NSBoxCustom)
        effect.setBorderWidth_(0)
        effect.setContentViewMargins_((0, 0))
        effect.setFillColor_(NS.NSColor.windowBackgroundColor())
    if not sidebar:
        effect.setWantsLayer_(True)
        effect.layer().setCornerRadius_(radius)
        effect.layer().setCornerCurve_(Quartz.kCACornerCurveContinuous)
        effect.layer().setMasksToBounds_(True)
        effect.layer().setBorderWidth_(0.75)
        effect.layer().setBorderColor_(NS.NSColor.separatorColor().CGColor())
    content.setFrame_(effect.bounds())
    content.setAutoresizingMask_(STRETCH)
    effect.addSubview_(content)
    return effect


def action_group(content, mode):
    # Nearby glass controls should share a single sampling pass.
    if mode == "liquid":
        cls = NS.NSClassFromString("NSGlassEffectContainerView")
        if cls and cls.instancesRespondToSelector_("setContentView:"):
            return host_content(cls.alloc().initWithFrame_(content.frame()), content)
    return content
