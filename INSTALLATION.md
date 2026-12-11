# Installation

Two things get installed: the Swift package for command-line work on a Mac, and
the app on a phone. Neither is required for the other.

## Requirements

- Xcode 26.0 or later with an iOS 17.4+ SDK. `MLComputePlan` is
  `iOS 17.4 / macOS 14.4`, so an older SDK will fail to compile `CoreMLRunner`.
- Swift 6.0+ for the package (the manifest says Swift 5 language mode on
  purpose — see below).
- Python 3.11+ with `numpy` and `coremltools` **only** to regenerate models.
  Everything else in `scripts/` is standard library.

## The package, on a Mac

```sh
git clone https://github.com/nurssssky-alt/siri-research.git
cd siri-research/packages/ResearchCore
swift build -c release
swift test
```

The interesting binary is `researchctl`:

```sh
swift build -c release
./.build/release/researchctl device --json device.json
./.build/release/researchctl models ../../models/generated --iterations 20 \
    --json ../../results/intel/coreml-host.json
./.build/release/researchctl run ../../models/generated/M04.mlpackage \
    --policy cpuAndNeuralEngine --iterations 20 --json one.json
./.build/release/researchctl mps --json ../../results/intel/mps-host.json
```

`mps` spawns one child process per graph. That is not tidiness: on a host whose
Metal driver does not implement the graph, the process aborts, and a single
process would take the whole suite down with it.

## Regenerating the test models

The generated packages are git-ignored (they are build products, and a
`.mlpackage` is a directory with a protobuf inside). Regenerate them:

```sh
python3 -m venv .venv
.venv/bin/pip install coremltools numpy
.venv/bin/python scripts/generate_test_models.py --out models/generated
.venv/bin/python scripts/check_references.py models/generated
```

The last command loads each package CPU-only and compares its output to the
numpy reference that ships beside it. It exits non-zero on a mismatch, and it
should print `16/16 models agree` on a healthy tree. If it does not, the models
are wrong and no device measurement built on them means anything.

Model generation needs an iOS 17 conversion target. The iOS 18 serialiser omits
`validate_indices` on `gather`, which makes `M06` and `M09` fail at load with a
clear error and no obvious cause.

## The app on a device

The project is `apps/SiriResearchLab/SiriResearchLab.xcodeproj`, authored by
hand, referencing `packages/ResearchCore` as a local package.

```sh
cd apps/SiriResearchLab
xcodebuild -project SiriResearchLab.xcodeproj -list
```

### Build and install, signed

Set your team once. The bundle identifier is
`com.nurssssky.SiriResearchLab` — change it to something unique to you, because
two people cannot share one bundle identifier in a free provisioning profile.

```sh
# pick your team
security find-identity -v -p codesigning

# build for the attached device
xcodebuild -project SiriResearchLab.xcodeproj \
    -scheme SiriResearchLab \
    -destination 'id=<DEVICE-UDID>' \
    -configuration Release \
    -derivedDataPath build \
    DEVELOPMENT_TEAM=<TEAMID> \
    -allowProvisioningUpdates build
```

Then install and launch:

```sh
xcrun devicectl list devices
xcrun devicectl device install app \
    --device <DEVICE-UDID> build/Build/Products/Release-iphoneos/SiriResearchLab.app
xcrun devicectl device process launch \
    --device <DEVICE-UDID> com.nurssssky.SiriResearchLab
```

If you prefer the GUI: open the project in Xcode, select the target, set
*Signing & Capabilities* to your team, pick the device in the toolbar, and press
Run.

### What can stop the install

These are the failures actually seen while setting this up, in order of
likelihood.

**The device is not reachable.** `xcrun devicectl list devices` shows a state of
`unavailable` when the phone is locked, asleep, or not on the same network as the
Mac. `paired` alone is not enough — the tunnel has to be up. Plug in a cable, or
put both machines on one network with Wi-Fi sync enabled, unlock the phone, and
re-check. The device identifier in `devicectl` is a `coredevice` UUID, not the
UDID Xcode uses; both appear in `devicectl list devices --verbose`.

**Xcode has no provisioning profile for the device.** `-allowProvisioningUpdates`
lets `xcodebuild` create one, but it needs a signed-in Apple ID in
*Xcode → Settings → Accounts* and the device must be registered in that team.
Without it the build fails with "No signing certificate" or "No profiles for
'com.nurssssky.SiriResearchLab' were found".

**The app is untrusted on first launch.** iOS refuses to open an app signed by a
free profile until you trust it: *Settings → General → VPN & Device Management →
Developer App → Trust*. This is a manual step and cannot be automated.

**A free profile expires in seven days.** The app stops launching after that;
rebuild to renew.

**The build times out waiting for the destination** because the device dropped
off mid-build. Reconnect and rebuild; `xcodebuild` does not retry a destination
that disappears.

### Headless run

Tapping a button cannot be reproduced by anyone else, and on a physical phone it
cannot be observed from the host. Launch with an argument instead:

```sh
xcrun devicectl device process launch --device <UDID> \
    com.nurssssky.SiriResearchLab -- -autoRun YES -iterations 20
```

The suite starts on its own, keeps the screen awake, stops at a thermal state of
`serious`, and writes `Documents/siri-research.json` after every run, so a
partial suite leaves behind exactly what it measured.

Pass a value. `-autoRun` alone reads as false, because `NSArgumentDomain` parses
`-key value` pairs and a bare flag takes the next token as its value.

Add `-RESEARCH_TRACE YES` to print each stage as it completes; without it a
stalled run is indistinguishable from a slow one.

### Pull a report off the device

```sh
xcrun devicectl device copy from --device <UDID> \
    --domain-type appDataContainer \
    --domain-identifier com.nurssssky.SiriResearchLab \
    --source Documents/siri-research.json \
    --destination results/a14/coreml-a14.json
```

### Reinstalling keeps the old reports

Reports append. After a re-install, the container still holds the previous run,
so a "clean" 64-run suite produces 128 reports. Uninstall first when you want a
clean record:

```sh
xcrun devicectl device uninstall app --device <UDID> com.nurssssky.SiriResearchLab
```

### Running without signing, to check the code compiles

```sh
xcodebuild -project SiriResearchLab.xcodeproj -scheme SiriResearchLab \
    -destination 'generic/platform=iOS' -configuration Debug \
    CODE_SIGNING_ALLOWED=NO build
```

This proves the sources compile for iOS. It proves nothing about the device and
produces nothing installable.

## Models in the app

The app reads `.mlpackage` and `.mlmodelc` files from its own bundle. Add
`models/generated` to the target as a folder reference, or drop the packages in
through Xcode. A build with no models still starts: the Core ML Lab says so
instead of showing an empty list.

Do not commit the generated packages. They are reproducible from
`scripts/generate_test_models.py` and belong in a build artefact.

## Nothing else

There is no analytics SDK, no crash reporter, no account system and no network
entitlement. If you find one, it is a bug.
