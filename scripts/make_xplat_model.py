"""Build the small ML Program that the cross-device probe runs.

The point of the model is to be boring: a few convolution and activation
layers with fixed shapes, no text, no tokenizer, no Apple Intelligence asset.
Two devices that disagree about it disagree about Core ML itself, which is
exactly the question the research cannot answer from shipped binaries alone.

`coremltools` is required to build the model; the probe
(`scripts/probes/xplat_probe.swift`) is what runs on the devices and needs
nothing but Core ML.

Usage:
    make_xplat_model.py -o out/xplat.mlpackage [--weights-seed 1]
    make_xplat_model.py -o out/xplat.mlpackage --reference out/reference.json

`--reference` runs the freshly built model once on the building machine and
stores the first output values, so another device can compare arithmetic, not
just placement.
"""

import argparse
import json
import os
import sys

import numpy as np

try:
    import coremltools as ct
    from coremltools.converters.mil import Builder as mb
    from coremltools.converters.mil.mil import types as miltypes
except ImportError:  # pragma: no cover - dependency is documented
    sys.exit("coremltools is required: python3 -m pip install coremltools")

SHAPE = (1, 3, 64, 64)


def weight(rng, shape):
    return rng.uniform(-0.5, 0.5, size=shape).astype(np.float16)


def build(seed=1):
    rng = np.random.default_rng(seed)
    conv1 = weight(rng, (16, 3, 3, 3))
    conv2 = weight(rng, (32, 16, 3, 3))
    bias2 = weight(rng, (32,))

    @mb.program(input_specs=[mb.TensorSpec(shape=SHAPE, dtype=miltypes.fp16)])
    def program(x):
        first = mb.conv(x=x, weight=conv1, strides=(1, 1), pad_type="same",
                        name="conv1")
        first = mb.relu(x=first, name="relu1")
        first = mb.max_pool(x=first, kernel_sizes=(2, 2), strides=(2, 2),
                            pad_type="valid", name="pool1")
        second = mb.conv(x=first, weight=conv2, strides=(1, 1),
                         pad_type="same", name="conv2")
        second = mb.add(x=second, y=bias2, name="bias")
        second = mb.relu(x=second, name="relu2")
        pooled = mb.avg_pool(x=second, kernel_sizes=(4, 4), strides=(4, 4),
                             pad_type="valid", name="pool2")
        flat = mb.reshape(x=pooled, shape=(1, -1), name="flatten")
        return mb.softmax(x=flat, axis=1, name="probs")

    return program


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("-o", "--output", required=True,
                        help="path of the .mlpackage to write")
    parser.add_argument("--weights-seed", type=int, default=1)
    parser.add_argument("--reference", metavar="PATH",
                        help="write first output values after one local run")
    args = parser.parse_args(argv)

    program = build(args.weights_seed)
    model = ct.convert(program,
                       inputs=[ct.TensorType(name="image", shape=SHAPE)],
                       convert_to="mlprogram",
                       minimum_deployment_target=ct.target.iOS17,
                       compute_units=ct.ComputeUnit.ALL,
                       compute_precision=ct.precision.FLOAT16)

    if os.path.exists(args.output):
        import shutil
        shutil.rmtree(args.output)
    model.save(args.output)
    print("wrote %s" % args.output)

    if args.reference:
        rng = np.random.default_rng(0)
        image = rng.uniform(-1.0, 1.0, size=SHAPE).astype(np.float32)
        result = model.predict({"image": image})
        name = sorted(result)[0]
        values = np.asarray(result[name]).ravel()[:8].tolist()
        payload = {"model": os.path.basename(args.output),
                   "weights_seed": args.weights_seed,
                   "input_shape": list(SHAPE),
                   "input_seed": 0,
                   "output_name": name,
                   "reference_output": [float(v) for v in values]}
        with open(args.reference, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
            handle.write("\n")
        print("wrote %s" % args.reference)
    return 0


if __name__ == "__main__":
    sys.exit(main())
