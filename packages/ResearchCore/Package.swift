// swift-tools-version:5.9
import PackageDescription

// ResearchCore is the one place the measurement logic lives. The SwiftUI app,
// the command line tool and the unit tests all call into this module, so the
// numbers a phone produces and the numbers a CI job produces come from the
// same code path.
//
// Language mode stays at Swift 5 on purpose: the Core ML and MPSGraph entry
// points used here are not Sendable, and marking the whole measurement layer
// as such would be a claim the code cannot keep.
let package = Package(
    name: "ResearchCore",
    platforms: [.macOS(.v14), .iOS(.v17)],
    products: [
        .library(name: "ResearchCore", targets: ["ResearchCore"]),
        .executable(name: "researchctl", targets: ["researchctl"]),
    ],
    targets: [
        .target(name: "ResearchCore"),
        .executableTarget(name: "researchctl", dependencies: ["ResearchCore"]),
        .testTarget(name: "ResearchCoreTests", dependencies: ["ResearchCore"]),
    ],
    swiftLanguageVersions: [.v5]
)
