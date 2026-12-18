"""AppKit materials for view trees that actually own the controls they display."""

import AppKit as NS
import Quartz


STRETCH = NS.NSViewWidthSizable | NS.NSViewHeightSizable
SIDEBAR_RADIUS = 17


def _dark(appearance):
    return appearance.bestMatchFromAppearancesWithNames_(
        [NS.NSAppearanceNameAqua, NS.NSAppearanceNameDarkAqua]) == NS.NSAppearanceNameDarkAqua


def sidebar_ink(appearance):
    # Keep the active item readable over a bright wallpaper in either theme.
    if _dark(appearance):
        return NS.NSColor.whiteColor()
    return NS.NSColor.controlAccentColor().blendedColorWithFraction_ofColor_(.27, NS.NSColor.blackColor())


def _rounded(rect, radius):
    return NS.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(rect, radius, radius)


def _rim(rect, radius, strength):
    """Light only the bevel. The middle stays open to the system backdrop."""
    edge = _rounded(rect, radius)
    edge.appendBezierPath_(_rounded(NS.NSInsetRect(rect, 1, 1), radius - 1))
    edge.setWindingRule_(NS.NSEvenOddWindingRule)
    stops = [NS.NSColor.whiteColor().colorWithAlphaComponent_(strength * light)
             for light in (1, .22, .04, .55)]
    NS.NSGradient.alloc().initWithColors_(stops).drawInBezierPath_angle_(edge, -55)


class SidebarRim(NS.NSView):
    """A non-interactive frame around the older AppKit backdrop."""

    def hitTest_(self, point):
        return None

    def drawRect_(self, dirty):
        bounds = self.bounds()
        panel = NS.NSInsetRect(bounds, 4, 4)
        # Cover just the outside corners and gutter with the document material.
        # Keeping the blur full-size prevents transparent seams over other apps.
        outside = NS.NSBezierPath.bezierPathWithRect_(bounds)
        outside.appendBezierPath_(_rounded(panel, SIDEBAR_RADIUS))
        outside.setWindingRule_(NS.NSEvenOddWindingRule)
        NS.NSColor.textBackgroundColor().setFill()
        outside.fill()
        outline = _rounded(panel, SIDEBAR_RADIUS)
        NS.NSColor.separatorColor().setStroke()
        outline.setLineWidth_(1)
        outline.stroke()
        _rim(panel, SIDEBAR_RADIUS, .58 if _dark(self.effectiveAppearance()) else .88)


class SidebarSelection(NS.NSView):
    """Moving highlight over the live sidebar, without a second backdrop pass."""

    def hitTest_(self, point):
        return None

    def drawRect_(self, dirty):
        rect = NS.NSInsetRect(self.bounds(), 1, 1)
        radius = rect.size.height / 2
        dark = _dark(self.effectiveAppearance())
        pill = _rounded(rect, radius)
        base = NS.NSColor.blackColor() if dark else NS.NSColor.whiteColor()
        base.colorWithAlphaComponent_(.26 if dark else .54).setFill()
        pill.fill()
        NS.NSColor.blackColor().colorWithAlphaComponent_(.13 if dark else .08).setStroke()
        pill.setLineWidth_(1)
        pill.stroke()
        _rim(rect, radius, .57 if dark else .94)


def sidebar_selection(frame, mode):
    if mode != "solid":
        return SidebarSelection.alloc().initWithFrame_(frame)
    selection = NS.NSBox.alloc().initWithFrame_(frame)
    selection.setBoxType_(NS.NSBoxCustom)
    selection.setBorderWidth_(0)
    selection.setCornerRadius_(frame.size.height / 2)
    selection.setFillColor_(NS.NSColor.quaternaryLabelColor())
    return selection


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
    radius = SIDEBAR_RADIUS if sidebar else frame.size.height / 2
    if mode == "liquid":
        effect = glass_class().alloc().initWithFrame_(frame)
        effect.setCornerRadius_(radius)
        return host_content(effect, content)

    if mode == "vibrancy":
        effect = NS.NSVisualEffectView.alloc().initWithFrame_(frame)
        # Sidebar samples the actual desktop. The floating controls sample
        # our own scrolling document, never other windows through the document.
        # The popover material preserves more of the actual background color
        # than the legacy sidebar material without reducing blur opacity.
        effect.setMaterial_(NS.NSVisualEffectMaterialPopover)
        effect.setBlendingMode_(NS.NSVisualEffectBlendingModeBehindWindow if sidebar
                                else NS.NSVisualEffectBlendingModeWithinWindow)
        effect.setState_(NS.NSVisualEffectStateActive)
        if sidebar:
            # Lowering the view's alpha would also pass unblurred pixels from
            # windows underneath. Let AppKit alone choose the translucency.
            rail = NS.NSView.alloc().initWithFrame_(frame)
            effect.setFrame_(rail.bounds())
            effect.setAutoresizingMask_(STRETCH)
            rail.addSubview_(effect)
            rim = SidebarRim.alloc().initWithFrame_(rail.bounds())
            rim.setAutoresizingMask_(STRETCH)
            rail.addSubview_(rim)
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
