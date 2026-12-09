# Sources

Every claim in this repository traces back to one of the artefacts below. Paths
are from macOS 26.7.1 (25G241) on an Intel host and from the iOS 26.5
simulator runtime unless stated otherwise.

## Binaries inspected

| what | path |
| --- | --- |
| dyld shared cache (macOS x86_64) | `/System/Volumes/Preboot/Cryptexes/OS/System/Library/dyld/dyld_shared_cache_x86_64h{,.01..}` |
| `Espresso` (E5 compiler + loader) | `<simruntime>/System/Library/PrivateFrameworks/Espresso.framework/Espresso` |
| `ANECompiler` | `/System/Library/PrivateFrameworks/ANECompiler.framework` (in shared cache) |
| `AppleNeuralEngine` | `/System/Library/PrivateFrameworks/AppleNeuralEngine.framework` (in shared cache) |
| `ParavirtualizedANE` | `/System/Library/PrivateFrameworks/ParavirtualizedANE.framework` (in shared cache) |
| `CoreML` | `/System/Library/Frameworks/CoreML.framework` (in shared cache) |
| `modelcatalogdump`, `modelmanagerdump` | `/usr/bin/` |
| `coremlcompiler` | `/Applications/Xcode.app/Contents/Developer/Toolchains/XcodeDefault.xctoolchain/usr/bin/coremlcompiler` |
| host `Espresso` with the AOT driver | `/System/Library/PrivateFrameworks/Espresso.framework/Versions/A/Espresso` |
| ANE firmware, A14 and M1 | `Firmware/ane/*.im4p` inside the iOS 27, iPadOS 27 and `UniversalMac` 27 restore images |
| restore-image listing | Apple's `updates.cdn-apple.com` content, read with `scripts/ipsw_listing.py`; device URLs from `api.ipsw.me` |

`<simruntime>` = `/Library/Developer/CoreSimulator/Volumes/iOS_23F77/Library/Developer/CoreSimulator/Profiles/Runtimes/iOS 26.5.simruntime/Contents/Resources/RuntimeRoot`.

## Symbols and strings relied on

| evidence | how it was obtained |
| --- | --- |
| `_ZNK21E5PlatformManagerImpl33GetPlatformBundleNamesForPlatformEN4E5RT8PlatformE` | `strings` in the shared cache |
| `Unable to find a valid E5 in provided path . Found bundles : { }. Expected : { }.` | shared cache |
| `GetPlatformsInCompositeBundle`, `GetE5PathFromCompositeBundleForPlatformIdentifierOverride` | shared cache |
| `H13G.bundle`, `H14G.N301.bundle`, `H17G.N301a.bundle` | shared cache (composite bundle names) |
| `esso17ANECompilerEngine19ANEArchitectureH13GE` (and siblings) | shared cache |
| Espresso CLI help: `--e5-platforms`, `--e5-platform-families`, on-device compilation, JIT bundles | `Espresso` binary, string block around offset 12.8 MB |
| `h13p h13c h13d h13s` / `t8101` adjacency | `Espresso` binary, `__cstring` block |
| `BNNSConvertTargetSoC` arch list (`h13p`..`h18p`, `m9`..`m11`) | shared cache |

## Model containers examined

| container | chip variants | note |
| --- | --- | --- |
| `CoreSceneUnderstanding.framework` candidates | `H13, H13G, H14, H14G, H15, H15G, H16, H16G, H17, H17G, H18, jit` | classic `model.hwx` and `<PLATFORM>.e5` both present |
| `TextRecognition.framework` models | `model.H13/H14/H15.espresso.hwx` | Espresso weight naming |
| `VoiceActions.framework` resources | `universal` only | `ANE_AX_FP16_20240430.e5`, `VAD_ANE.e5`, `AVS_embedding_ztcurt8my3_40.e5` |
| `com_apple_MobileAsset_UAF_Siri_Understanding` | none | Kaldi-style ASR assets, CPU |
| `com_apple_MobileAsset_UAF_Siri_TextToSpeech` | none | 490 MiB voice data |

## Asset metadata

| what | path |
| --- | --- |
| planner asset set | `.../com_apple_MobileAsset_UAF_Siri_PlatformAssets/purpose_auto/<sha1>.asset/AssetData/27.3/AssetSets/com.apple.if.planner.plist` |
| model catalogue asset set | `.../27.3/AssetSets/com.apple.modelcatalog.plist` (264 KiB) |
| handwriting synthesis | `.../27.3/AssetSets/com.apple.MobileAsset.UAF.Handwriting.Synthesis.plist` |
| usage aliases | `.../27.3/UsageAliases/` (2883 entries) |

`com.apple.if.planner.plist` names the pipeline assets and their language
specifiers:

```
com.apple.if.planner.context_filter          {ae.language}
com.apple.if.planner.uaf.metadata            (IgnoreOSCompatibility: true)
com.apple.if.planner.nlrouter.tokenizer      {nlrouter.language}, {ae.language}
com.apple.if.planner.nlrouter.base           {nlrouter.language}, {ae.language}
```

## Restore images used

| device | identifier | what was taken |
| --- | --- | --- |
| iPhone 12 Pro | `iPhone13,3` | `Firmware/ane/h13_ane_fw_styx_d5x.im4p` |
| iPad Air 4 | `iPad13,1` | `Firmware/ane/h13_ane_fw_styx_j30x.im4p` |
| iPad Pro 12.9" 5th gen | `iPad13,8` | `Firmware/ane/h13_ane_fw_styx_j5x.im4p` |
| iPhone 13 Pro | `iPhone14,2` | `Firmware/ane/h14_ane_fw_bia_d6x.im4p` |
| iPad Pro 11" 4th gen | `iPad14,3` | `Firmware/ane/h14_ane_fw_bia_j6x.im4p` |
| MacBook Pro 13" M1 | `MacBookPro17,1` | the whole `Firmware/ane/` directory of `UniversalMac_27.2.1_26B131_Restore.ipsw` |

Only the versions listed by `api.ipsw.me` at the time of the run were used, and
no image was downloaded in full: members were extracted by range request.

## Public references checked

| reference | what it contributed |
| --- | --- |
| Apple, Core ML `MLComputePlan` / `MLComputeDevice` API (SDK `.swiftinterface`) | the probe's API surface: `deviceUsage(for:)`, `.cpu/.gpu/.neuralEngine` |
| Apple, Core ML Tools documentation | `ct.convert(..., compute_units=...)`, ML Program format |
| Apple, `macos-26-arm64` runner image manifest | runner OS 26.7.2, Darwin 25.6.0, Python 3.11-3.15, Xcode 27 |
| Anemll / ANE research community (public discussions of `h13`/`h13g` naming) | corroborates the `H13` = A14, `H13G` = M1 reading; treated as inference, not proof |
| Asahi Linux ANE documentation | public confirmation that the ANE is driven by a firmware blob with a versioned ABI (context for why per-chip compilation exists) |

No public source was found that states the A14/M1 instruction-set relationship
explicitly, which is why this repository separates "proven" from "inferred" in
`RESEARCH.md`.

## Diagnostics supplied with the original question

iPhone 12 Pro (`iPhone13,3`), iOS 27.0.1 (24A446): loader and pipeline log
lines quoted in `MODEL_INVENTORY.md`. These are inputs to the analysis, not
outputs of this repository, and no device was modified to obtain them.
