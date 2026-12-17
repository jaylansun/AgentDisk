"""Small, local previews from already validated bytes. No file URLs in WebKit."""

import base64

if __package__:
    from .storage import Unavailable
else:
    from storage import Unavailable


MAX_INPUT = 32 * 1024 * 1024
MAX_PIXELS = 64 * 1024 * 1024
FORMATS = {
    "png": "public.png", "jpg": "public.jpeg", "jpeg": "public.jpeg",
    "pgm": "public.pbm", "webp": "org.webmproject.webp", "bmp": "com.microsoft.bmp",
    "heic": "public.heic", "heif": "public.heif", "avif": "public.avif",
    "gif": "com.compuserve.gif", "tif": "public.tiff", "tiff": "public.tiff",
}


def thumbnail(raw, ext, large):
    # Lazy imports keep the scan and startup paths independent of the decoder.
    import AppKit as NS
    import Foundation as F
    import Quartz as Q
    import objc

    invalid = "无法预览这张图片，请在 Finder 中核对"
    with objc.autorelease_pool():
        data = F.NSData.dataWithBytes_length_(raw, len(raw))
        source = Q.CGImageSourceCreateWithData(data, {Q.kCGImageSourceShouldCache: False})
        if (not source or Q.CGImageSourceGetType(source) != FORMATS.get(ext)
                or (ext == "pgm" and raw[:2] not in (b"P5", b"P2"))
                or Q.CGImageSourceGetCount(source) < 1):
            raise Unavailable(invalid)
        props = Q.CGImageSourceCopyPropertiesAtIndex(source, 0, None) or {}
        w = int(props.get(Q.kCGImagePropertyPixelWidth, 0))
        h = int(props.get(Q.kCGImagePropertyPixelHeight, 0))
        if w < 1 or h < 1 or max(w, h) > 32768 or w * h > MAX_PIXELS:
            raise Unavailable("图片尺寸异常或过大，请在 Finder 中核对")
        side = 768 if large else 256
        image = Q.CGImageSourceCreateThumbnailAtIndex(source, 0, {
            Q.kCGImageSourceCreateThumbnailFromImageAlways: True,
            Q.kCGImageSourceCreateThumbnailWithTransform: True,
            Q.kCGImageSourceThumbnailMaxPixelSize: side,
        })
        if not image or Q.CGImageSourceGetStatusAtIndex(source, 0) != Q.kCGImageStatusComplete:
            raise Unavailable(invalid)
        # Redraw in sRGB so EXIF, GPS and embedded profiles are never copied to the UI.
        width, height = Q.CGImageGetWidth(image), Q.CGImageGetHeight(image)
        if not (0 < width <= side and 0 < height <= side):
            raise Unavailable(invalid)
        color = Q.CGColorSpaceCreateWithName(Q.kCGColorSpaceSRGB)
        bitmap = Q.CGBitmapContextCreate(None, width, height, 8, 0, color, Q.kCGImageAlphaNoneSkipLast)
        rect = Q.CGRectMake(0, 0, width, height)
        Q.CGContextSetRGBFillColor(bitmap, .92, .93, .94, 1)
        Q.CGContextFillRect(bitmap, rect)
        Q.CGContextDrawImage(bitmap, rect, image)
        rep = NS.NSBitmapImageRep.alloc().initWithCGImage_(Q.CGBitmapContextCreateImage(bitmap))
        encoded = rep.representationUsingType_properties_(
            NS.NSBitmapImageFileTypeJPEG, {NS.NSImageCompressionFactor: .82})
        if not encoded or len(encoded) > 1024 * 1024:
            raise Unavailable(invalid)
        return dict(src="data:image/jpeg;base64," + base64.b64encode(bytes(encoded)).decode("ascii"),
                    width=w, height=h)
