# What would settle the open question

The open question is narrow: is an `H13G` (M1) Neural Engine graph executable
on an `H13` (A14) Neural Engine? Everything else is already answered by the
artefacts in this repository.

## The decisive experiment

No Apple weights are needed. A Core ML program written from scratch exercises
the same packaging and the same loader.

**Requirements:** one M1-class Mac and one A14-class device (`iPhone12,x` or
`iPhone13,x`), both owned by the researcher, plus a free Apple developer
signing identity for the device build. Nothing is jailbroken; nothing is
bypassed.

1. On the Mac, build a small ML Program (matrix multiply plus a few elementwise
   ops, half precision) and compile it with `coremlcompiler`.
2. Load it once on the Mac with `MLModelConfiguration.computeUnits = .cpuAndNeuralEngine`.
   Core ML writes `model.specialization.bundle/H13G.bundle` (expected; E5
   confirms the name).
3. Copy *only* that `H13G.bundle` into the container of the same model on the
   device, or build a container by hand that contains `H13G.bundle` alone.
4. Load it on the device with the same configuration and run one inference.
5. Record: whether the loader finds the bundle (it should, `H13G` is in the
   family list), whether `MLComputePlan` reports the op on `.neuralEngine`, and
   whether the outputs match the Mac bit-for-bit or approximately.

**Outcomes and what they mean:**

| outcome | interpretation |
| --- | --- |
| loads and runs with matching output | the ANE instruction sets are compatible for this graph; the only real blocker for Apple Intelligence models is asset selection |
| loads, runs, wrong output | instruction set compatible enough to execute but semantics differ (quantisation, rounding); still not "impossible" |
| loads, fails at inference | name-compatible, instruction-incompatible: the `H13GE` architecture case exists for a reason |
| loader rejects `H13G` on device | contradicts the device log; would mean the family list is advisory only |

## Instrumentation that makes it cheap to repeat

`scripts/coreml_platform_probe.py` already performs steps 1-2 on any host and
reports which platform bundle appears, so the Mac half is one command. Extend
it with a `--copy-to <container>` mode to do step 3 automatically, and with an
output-comparison mode to classify the result as in the table above.

## Secondary questions worth one run each

1. **Does `jit.bundle` load on both chips?** If a JIT bundle runs on A14 and
   M1 from the same container, on-device compilation is the portable path and
   chip-specific bundles are an optimisation, not a requirement.
2. **What does `universal.bundle` contain?** Disassembling a `universal`
   payload from a shipping container (metadata only, no weights published)
   would show whether it is a classic Espresso network or a plain CPU graph.
3. **Does the A14 ANE accept the full H17 graph?** The observed failure was a
   missing bundle, not an execution error, so this was never tested. A model
   compiled for H17 and forced onto an H13 device would answer whether the
   `H17` payload was rejected only because of its name.

## Infrastructure gaps

- GitHub-hosted ARM64 macOS runners are virtual machines. If
  `kern.hv_vmm_present` is 1 and no ANE device is present, the platform probe
  will report `platforms_observed: []` there too, and CI cannot answer the
  chip question. That result is itself worth recording: it tells the next
  researcher not to spend runner minutes on it.
- `ParavirtualizedANE.framework` exists on macOS 26 and implements
  `_ANEVirtualPlatformClient requestWithVirtualANEModel:`. If a VM can be given
  a paravirtualised ANE, a runner *could* exercise the ANE path - but that
  requires a host that exposes it, which hosted runners do not document.
