# What actually ships

Two environments were inventoried. Both are ordinary machines: one Intel
macOS host (macOS 26.7.1) and one iOS 26.5 simulator runtime. Neither was
modified.

## macOS host (Intel, macOS 26.7.1)

`scripts/discover_models.sh` over `/System/Library` and `/Library`:

| kind | entries | size |
| --- | ---: | ---: |
| `mlmodelc` | 292 | 682 MiB |
| `hwx-weight-file` | 77 | 338 MiB |
| `e5` | 6 | 2 MiB |
| `mlpackage` | 3 | 6 MiB |
| `other` (mostly SDK headers) | 147 | 6 MiB |

### Apple Intelligence payloads

There are none. The complete absence is verifiable in three ways:

1. no `instruct_3b`, `instruct_300m`, `nlrouter`, `tool_retrieval` or
   `AppleEmbeddingModel` container exists anywhere on disk;
2. the only `.e5` files belong to `VoiceActions.framework`:
   `ANE_AX_FP16_20240430.e5`, `VAD_ANE.e5`,
   `AVS_embedding_ztcurt8my3_40.e5`, each wrapped in
   `model.bundle/universal.bundle/universal.e5`;
3. `modelcatalogdump` enumerates 535 catalogue assets and marks **none** as
   available, in any of the 25 languages it lists.

The 535 entries are metadata only, so their presence proves the *catalogue* is
complete on a device that cannot use it:

```
com.apple.fm.language.instruct_3b.base            ... ❌ in all 25 languages
com.apple.fm.language.instruct_300m.base          ... ❌ in all 25 languages
com.apple.fm.language.instruct_3b.tokenizer       ... ❌ in all 25 languages
com.apple.if.planner.nlrouter.base.{language}     ...
```

### What *is* present

| family | examples | chip variants |
| --- | --- | --- |
| dictation / speech recognition | `megatron_hsjs_8bit_compressed_v1.mlmodelc` (27 copies), `megatron_8bit_compressed_v1.mlmodelc` (19), `U2Head.mlmodelc` (18), `wavernn_*_model.mlmodelc` (8 each) | Espresso `.hwx` per chip (`model.H13/H14/H15.espresso.hwx`) |
| Siri understanding (UAF assets) | `com_apple_MobileAsset_UAF_Siri_Understanding` (193 MiB): `AM`, `qnnlm`, `graph`, `G2P`, `ncs` | none - Kaldi-style `.fst`/`.nnet`, CPU only |
| Siri speech synthesis (UAF assets) | `com_apple_MobileAsset_UAF_Siri_TextToSpeech` (490 MiB): `.dat`, `.caf` | none |
| vision | `CoreSceneUnderstanding.framework` candidates, `TextRecognition.framework` | `H13`..`H18` + `jit` |

The distinction matters: Apple's *Siri* on-device assets are large but are not
Neural Engine graphs. The Neural Engine graphs come from Core ML containers,
and for language models those are downloaded per device, not installed.

## iOS 26.5 simulator runtime

The runtime root has no `AssetsV2` at all - no downloaded assets, exactly as
expected for a fresh runtime. It does contain the frameworks and one class of
multi-chip container, inside `CoreSceneUnderstanding.framework`:

```
SystemSearch/text_md7_6bit_ctx_512_77.mlmodelc/
├── H13.bundle/    H13G.bundle/   H14.bundle/   H14G.bundle/
├── H15.bundle/    H15G.bundle/   H16.bundle/   H16G.bundle/
├── H17.bundle/    H17G.bundle/   H18.bundle/   jit.bundle/
```

Each of those sub-bundles contains either `main/main_ane/model.hwx` (classic
Espresso weights) or `<PLATFORM>.e5` (E5 bundle). Both forms occur in the same
shipping container, which shows:

- the per-chip split is normal for shipping models, not an Apple Intelligence
  special case;
- the packaging can carry classic and E5 payloads side by side;
- `jit` is emitted next to the concrete chips, so on-device compilation is a
  first-class option that Apple uses for real models.

## The iPhone 12 Pro that motivated the question

From the device diagnostics (not collected by this repository, quoted as
input):

| observation | value |
| --- | --- |
| `_siriLinwoodSupported` | `0` |
| `_siriSAESupported` | `1` |
| feature flags | `INTELLIGENCEFLOW=1 NLROUTER=1 TOOLBOX=0` |
| orchestration | `orchestration mode chosen: SAE` |
| assets installed | `com.apple.fm.language.instruct_3b.base 14.0.81716.13.204836,0`, `com.apple.fm.language.instruct_300m.base 14.3.81749.13.204821,0`, `com.apple.if.planner.nlrouter.base.en 4000016.303.81716.13.202404,0`, `com.apple.if.planner.tool_retrieval.base.en 5000000.2.0.13.102805,0` |
| missing assets | `com.apple.fm.speech.detokenizer_v1`, `com.apple.fm.speech.tokenizer_v1.generic_sparse` |
| loader error | `Unable to find a valid E5 in provided path . Found bundles : { H17.bundle }` |
| other errors | `MADService.EmbeddingError Code=2`, `EmbeddingsDatabaseIndexingError Code=1`, `.functionName` must be nil unless ML Program |

Read together: the device is in the H13 family, the assets it holds are
versioned for the 14.x/18.2 era, and at least one payload it received is an
H17-only bundle. The pipeline degrades to the older SAE orchestration because
Linwood is unsupported on this device class, and the model loader fails on
top of that.
