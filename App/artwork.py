"""Shared, resolution-aware AppKit artwork for the sidebar and the status menu."""

import sys
from functools import lru_cache
from pathlib import Path

import AppKit as NS


@lru_cache(maxsize=2)
def app_icon(*, dock=False):
    """Keep the Dock artwork independent of the in-window and menu mark."""
    name = "AppIcon" if dock else "AgentDisk"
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
