import Darwin
import Foundation

struct ScanRoot: Sendable {
    let agent: String
    let path: String
}

struct DiskItem: Codable, Sendable {
    let path: String
    let bytes: Int64
    let modified: Date?
}

struct DiskGroup: Identifiable, Codable, Sendable {
    var id: String { path }
    let agent: String
    let path: String
    let isDirectory: Bool
    let bytes: Int64
    let files: Int
    let latest: Date?
    let largest: [DiskItem]
}

struct ScanReport: Codable, Sendable {
    let groups: [DiskGroup]
    let skipped: Int
    let date: Date
}

enum DiskScanner {
    static func scan(roots: [ScanRoot], onProgress: (String) -> Void = { _ in }) -> ScanReport {
        var walker = MetadataWalker()
        for root in roots {
            onProgress(root.agent)
            walker.collect(root)
        }
        return walker.report()
    }
}
