"""Shared, resolution-aware AppKit artwork for the sidebar and the status menu."""

import base64
import sys
from functools import lru_cache
from pathlib import Path

import AppKit as NS
import objc


def app_thumbnails(rows):
    """Render small system icons off screen on demand. Cap the total WebKit payload."""
    remaining = 1024 * 1024
    for row in rows:
        if row.get("retry"):
            continue
        if remaining <= 0:
            break
        with objc.autorelease_pool():
            try:
                image = NS.NSWorkspace.sharedWorkspace().iconForFile_(row["path"])
                bitmap = NS.NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
                    None, 64, 64, 8, 4, True, False, NS.NSDeviceRGBColorSpace, 0, 0)
                NS.NSGraphicsContext.saveGraphicsState()
                try:
                    context = NS.NSGraphicsContext.graphicsContextWithBitmapImageRep_(bitmap)
                    NS.NSGraphicsContext.setCurrentContext_(context)
                    image.drawInRect_(NS.NSMakeRect(0, 0, 64, 64))
                finally:
                    NS.NSGraphicsContext.restoreGraphicsState()
                data = bitmap.representationUsingType_properties_(NS.NSBitmapImageFileTypePNG, {})
                icon = "data:image/png;base64," + base64.b64encode(bytes(data)).decode("ascii")
                remaining -= len(icon)
                if remaining >= 0:
                    row["icon"] = icon
            except Exception:
                # Invalid or unavailable icons must not prevent an inventory.
                continue


@lru_cache(maxsize=2)
def app_icon(*, menu=False):
    """Use the app mark in the Dock and sidebar, with separate artwork for the menu."""
    name = "AgentDisk" if menu else "AppIcon"
    if getattr(sys, "frozen", False):
        path = NS.NSBundle.mainBundle().pathForResource_ofType_(name, "icns")
    else:
        root = Path(__file__).resolve().parents[1]
        path = str(root / f"UI/.vite/{name}.iconset/icon_128x128.png")
    image = NS.NSImage.alloc().initWithContentsOfFile_(path) if path else None
    return image or NS.NSApplication.sharedApplication().applicationIconImage()


@lru_cache(maxsize=48)
def symbol(name, size=16, *, slot=0, gap=0):
    """Normalize the glyph box without inserting spacing characters in a title."""
    glyph = NS.NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, None)
    config = NS.NSImageSymbolConfiguration.configurationWithPointSize_weight_(size, NS.NSFontWeightRegular)
    glyph = glyph.imageWithSymbolConfiguration_(config)
    if not slot:
        return glyph
    width, height = glyph.size()
    factor = min(1, slot / max(width, height))
    width, height = round(width * factor), round(height * factor)
    rect = NS.NSMakeRect((slot - width) / 2, (slot - height) / 2, width, height)

    def draw(_):
        glyph.drawInRect_(rect)
        return True

    image = NS.NSImage.imageWithSize_flipped_drawingHandler_((slot + gap, slot), False, draw)
    image.setTemplate_(True)
    return image
