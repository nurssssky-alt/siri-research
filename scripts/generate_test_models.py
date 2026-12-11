#!/usr/bin/env python3
"""Generate the lab's test models and their CPU references.

Ten small programs, M01 to M10, each with deterministic weights and
deterministic inputs, each paired with a reference computed in plain numpy. The
reference is the ground truth: a device run is correct when it agrees with the
numbers this script wrote, not when the model merely loaded.

Everything here is synthetic. No Apple model is copied, converted or inspected.

    python3 scripts/generate_test_models.py --out models/generated
    python3 scripts/generate_test_models.py --out models/generated --only M04

Each model lands as ``<id>.mlpackage`` next to ``<id>.reference.json``, and the
set is described by ``models/generated/manifest.json``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np

try:
    import coremltools as ct
    from coremltools.converters.mil import Builder as mb
    from coremltools.converters.mil.mil import types as mil_types
except ImportError:  # pragma: no cover - environment problem, not logic
    sys.exit("coremltools is required: python3 -m pip install coremltools numpy")

SCHEMA_VERSION = 1
TARGET = ct.target.iOS17


# --------------------------------------------------------------------------
# Deterministic data
# --------------------------------------------------------------------------

def rng(seed: int) -> np.random.Generator:
    """One generator per seed, so weights never depend on call order."""
    return np.random.default_rng(seed)


def weights(seed: int, shape, scale: float = 0.2) -> np.ndarray:
    return ((rng(seed).random(shape, dtype=np.float32) - 0.5) * 2 * scale).astype(np.float32)


def unit_inputs(seed: int, shape) -> np.ndarray:
    return ((rng(seed).random(shape, dtype=np.float32) - 0.5) * 2).astype(np.float32)


def as_json(array: np.ndarray) -> dict:
    flat = np.asarray(array, dtype=np.float32).reshape(-1)
    return {"shape": list(np.shape(array)), "values": [float(v) for v in flat]}


# --------------------------------------------------------------------------
# Model descriptions
# --------------------------------------------------------------------------

@dataclass
class Model:
    id: str
    title: str
    precision: str
    tolerance: float
    # name -> (shape, dtype) for each network input
    inputs: list
    # reference(inputs: dict[str, np.ndarray]) -> np.ndarray
    reference: Callable[[dict], np.ndarray]
    # build(**named MIL tensors) -> MIL tensor
    build: Callable[..., object]
    # optional EnumeratedShapes for flexible input support
    enumerated: dict = field(default_factory=dict)
    # extra precision variants to emit alongside the primary model
    variants: list = field(default_factory=list)


def lin(w: np.ndarray) -> np.ndarray:
    """MIL `linear` wants (out, in); every reference here writes (in, out)."""
    return np.ascontiguousarray(w.T)


def _mask(seq: int) -> np.ndarray:
    return (np.triu(np.ones((seq, seq), dtype=np.float32), k=1) * -1e9).astype(np.float32)


# --------------------------------------------------------------------------
# M01 - convolution
# --------------------------------------------------------------------------

def model_m01() -> Model:
    w1 = weights(101, (8, 3, 3, 3))
    b1 = weights(102, (8,), 0.05)
    w2 = weights(103, (8, 8, 3, 3), 0.15)
    b2 = weights(104, (8,), 0.05)
    w3 = weights(105, (8, 8, 3, 3), 0.15)
    b3 = weights(106, (8,), 0.05)
    wfc = weights(107, (8, 10))
    bfc = weights(108, (10,), 0.05)
    seeded_input = unit_inputs(109, (1, 3, 32, 32))

    def conv(inp, w, b):
        n, c, h, wd = inp.shape
        oc, _, kh, kw = w.shape
        out = np.zeros((n, oc, h - kh + 1, wd - kw + 1), dtype=np.float32)
        for i in range(h - kh + 1):
            for j in range(wd - kw + 1):
                patch = inp[:, :, i:i + kh, j:j + kw]
                out[:, :, i, j] = np.tensordot(patch, w, axes=([1, 2, 3], [1, 2, 3])) + b
        return out

    def reference(inputs):
        x = inputs["image"]
        a = np.maximum(conv(x, w1, b1), 0)
        n, c, h, wd = a.shape
        a = a.reshape(n, c, h // 2, 2, wd // 2, 2).max(axis=(3, 5))
        r1 = np.maximum(conv(a, w2, b2), 0)
        r2 = np.maximum(conv(a, w3, b3), 0)
        pooled = (r1 + r2).mean(axis=(2, 3))
        return pooled @ wfc + bfc

    def build(image):
        c1 = mb.conv(x=image, weight=w1, bias=b1, pad_type="valid", strides=[1, 1], name="conv1")
        r1 = mb.relu(x=c1, name="relu1")
        p1 = mb.max_pool(x=r1, kernel_sizes=[2, 2], strides=[2, 2], pad_type="valid", name="pool1")
        c2 = mb.conv(x=p1, weight=w2, bias=b2, pad_type="valid", strides=[1, 1], name="conv2")
        r2 = mb.relu(x=c2, name="relu2")
        c3 = mb.conv(x=p1, weight=w3, bias=b3, pad_type="valid", strides=[1, 1], name="conv3")
        r3 = mb.relu(x=c3, name="relu3")
        merged = mb.add(x=r2, y=r3, name="residual")
        pooled = mb.reduce_mean(x=merged, axes=[2, 3], keep_dims=False, name="global_pool")
        return mb.linear(x=pooled, weight=lin(wfc), bias=bfc, name="fc")

    return Model("M01", "Basic convolution: conv, relu, pool, residual, fc", "fp32", 2e-3,
                 [("image", (1, 3, 32, 32), np.float32)], reference, build), seeded_input


# --------------------------------------------------------------------------
# M02 - matrix multiplication
# --------------------------------------------------------------------------

def model_m02() -> Model:
    w = weights(201, (64, 32))
    bias = weights(202, (32,), 0.05)
    wb = weights(204, (32, 16))
    wt = weights(206, (16, 8))
    xb = unit_inputs(205, (4, 16, 32))
    xt = unit_inputs(207, (4, 16, 32))

    def reference(inputs):
        x = inputs["x"]
        flat = x @ w + bias
        batched = np.matmul(xb, wb)
        # transpose then matmul: (4, 16, 32) -> (4, 32, 16) @ (16, 8)
        transposed = np.matmul(np.ascontiguousarray(xt.transpose(0, 2, 1)), wt)
        return np.concatenate([flat.reshape(-1), batched.reshape(-1),
                               transposed.reshape(-1)])

    def build(x):
        flat = mb.linear(x=x, weight=lin(w), bias=bias, name="matmul")
        b = mb.matmul(x=xb, y=wb, name="batched_matmul")
        t = mb.transpose(x=xt, perm=[0, 2, 1], name="transpose")
        tt = mb.matmul(x=t, y=wt, name="transposed_matmul")
        return mb.concat(values=[mb.reshape(x=flat, shape=[-1], name="f1"),
                                 mb.reshape(x=b, shape=[-1], name="f2"),
                                 mb.reshape(x=tt, shape=[-1], name="f3")],
                         axis=0, name="out")

    return Model("M02", "Matrix multiplication: matmul, batched, transpose, bias", "fp32", 2e-3,
                 [("x", (1, 64), np.float32)], reference, build)


# --------------------------------------------------------------------------
# M03 - normalization
# --------------------------------------------------------------------------

def model_m03() -> Model:
    gamma = (np.abs(weights(302, (64,))) + 0.5).astype(np.float32)
    beta = weights(303, (64,), 0.1)

    def reference(inputs):
        x = inputs["x"]
        mean = x.mean(axis=-1, keepdims=True)
        var = ((x - mean) ** 2).mean(axis=-1, keepdims=True)
        ln = (x - mean) / np.sqrt(var + 1e-5) * gamma + beta
        ms = (x ** 2).mean(axis=-1, keepdims=True)
        rms = x / np.sqrt(ms + 1e-5) * gamma
        total = x.sum(axis=-1, keepdims=True)
        return np.concatenate([ln.reshape(-1), rms.reshape(-1), total.reshape(-1)])

    def build(x):
        ln = mb.layer_norm(x=x, axes=[-1], gamma=gamma, beta=beta, name="layer_norm")
        sq = mb.mul(x=x, y=x, name="square")
        ms = mb.reduce_mean(x=sq, axes=[-1], keep_dims=True, name="mean_square")
        denom = mb.sqrt(x=mb.add(x=ms, y=np.float32(1e-5), name="ms_eps"), name="rms_denom")
        rms = mb.mul(x=mb.real_div(x=x, y=denom, name="rms_div"), y=gamma, name="rms")
        total = mb.reduce_sum(x=x, axes=[-1], keep_dims=True, name="total")
        return mb.concat(values=[mb.reshape(x=ln, shape=[-1], name="f1"),
                                 mb.reshape(x=rms, shape=[-1], name="f2"),
                                 mb.reshape(x=total, shape=[-1], name="f3")],
                         axis=0, name="out")

    return Model("M03", "Normalization: layernorm, rmsnorm, reductions", "fp32", 2e-3,
                 [("x", (1, 32, 64), np.float32)], reference, build)


# --------------------------------------------------------------------------
# M04 - attention
# --------------------------------------------------------------------------

SEQ, DIM = 8, 32


def _attention_weights(base_seed: int, scale: float = 0.12):
    return (weights(base_seed + 1, (DIM, DIM), scale),
            weights(base_seed + 2, (DIM, DIM), scale),
            weights(base_seed + 3, (DIM, DIM), scale),
            weights(base_seed + 4, (DIM, DIM), scale))


def _ln(a, gamma):
    m = a.mean(axis=-1, keepdims=True)
    v = ((a - m) ** 2).mean(axis=-1, keepdims=True)
    return (a - m) / np.sqrt(v + 1e-5) * gamma


def _softmax(a):
    a = a - a.max(axis=-1, keepdims=True)
    e = np.exp(a)
    return e / e.sum(axis=-1, keepdims=True)


def model_m04() -> Model:
    wq, wk, wv, wo = _attention_weights(400)
    mask = _mask(SEQ)

    def reference(inputs):
        x = inputs["x"]
        q, k, v = x @ wq, x @ wk, x @ wv
        scores = q @ np.ascontiguousarray(k.transpose(0, 2, 1)) / np.sqrt(DIM) + mask
        return (_softmax(scores) @ v) @ wo

    def build(x):
        q = mb.linear(x=x, weight=lin(wq), name="q_proj")
        k = mb.linear(x=x, weight=lin(wk), name="k_proj")
        v = mb.linear(x=x, weight=lin(wv), name="v_proj")
        kt = mb.transpose(x=k, perm=[0, 2, 1], name="k_transpose")
        scores = mb.matmul(x=q, y=kt, name="scores")
        scaled = mb.mul(x=scores, y=np.float32(1.0 / np.sqrt(DIM)), name="scaled")
        masked = mb.add(x=scaled, y=mask, name="causal_mask")
        probs = mb.softmax(x=masked, axis=-1, name="softmax")
        ctx = mb.matmul(x=probs, y=v, name="context")
        return mb.linear(x=ctx, weight=lin(wo), name="out_proj")

    return Model("M04", "Attention: qkv projections, causal softmax, output projection",
                 "fp32", 3e-3, [("x", (1, SEQ, DIM), np.float32)], reference, build)


# --------------------------------------------------------------------------
# M05 - transformer block
# --------------------------------------------------------------------------

def model_m05() -> Model:
    wq, wk, wv, wo = _attention_weights(500)
    w1 = weights(505, (DIM, 4 * DIM), 0.12)
    w2 = weights(506, (4 * DIM, DIM), 0.12)
    gamma = (np.abs(weights(507, (DIM,))) + 0.5).astype(np.float32)
    beta = weights(508, (DIM,), 0.05)

    def gelu(a):
        return 0.5 * a * (1 + np.tanh(np.sqrt(2 / np.pi) * (a + 0.044715 * a ** 3)))

    def reference(inputs):
        x = inputs["x"]
        h = _ln(x, gamma) * 1.0
        h = (x - x.mean(-1, keepdims=True)) / np.sqrt(((x - x.mean(-1, keepdims=True)) ** 2).mean(-1, keepdims=True) + 1e-5) * gamma + beta
        q, k, v = h @ wq, h @ wk, h @ wv
        scores = q @ np.ascontiguousarray(k.transpose(0, 2, 1)) / np.sqrt(DIM)
        attn = (_softmax(scores) @ v) @ wo
        h1 = x + attn
        m = h1.mean(-1, keepdims=True)
        vv = ((h1 - m) ** 2).mean(-1, keepdims=True)
        n2 = (h1 - m) / np.sqrt(vv + 1e-5) * gamma + beta
        return h1 + gelu(n2 @ w1) @ w2

    def build(x):
        h = mb.layer_norm(x=x, axes=[-1], gamma=gamma, beta=beta, name="ln1")
        q = mb.linear(x=h, weight=lin(wq), name="q")
        k = mb.linear(x=h, weight=lin(wk), name="k")
        v = mb.linear(x=h, weight=lin(wv), name="v")
        kt = mb.transpose(x=k, perm=[0, 2, 1], name="kt")
        scores = mb.matmul(x=q, y=kt, name="scores")
        probs = mb.softmax(x=mb.mul(x=scores, y=np.float32(1.0 / np.sqrt(DIM)), name="scaled"),
                           axis=-1, name="probs")
        attn = mb.linear(x=mb.matmul(x=probs, y=v, name="ctx"), weight=lin(wo), name="out_proj")
        h1 = mb.add(x=x, y=attn, name="residual1")
        n2 = mb.layer_norm(x=h1, axes=[-1], gamma=gamma, beta=beta, name="ln2")
        f1 = mb.gelu(x=mb.linear(x=n2, weight=lin(w1), name="fc1"), name="gelu")
        f2 = mb.linear(x=f1, weight=lin(w2), name="fc2")
        return mb.add(x=h1, y=f2, name="residual2")

    return Model("M05", "Transformer block: attention, residual, layernorm, GELU FFN",
                 "fp32", 5e-3, [("x", (1, SEQ, DIM), np.float32)], reference, build)


# --------------------------------------------------------------------------
# M06 - embedding
# --------------------------------------------------------------------------

VOCAB, EMB = 32, 16
TOKENS = np.array([[1, 5, 7, 3, 9, 2, 0, 4]], dtype=np.int32)


def model_m06() -> Model:
    table = weights(601, (VOCAB, EMB), 0.5)

    def reference(_inputs):
        pooled = table[TOKENS].mean(axis=1)
        return pooled / (np.linalg.norm(pooled, axis=-1, keepdims=True) + 1e-6)

    def build(tokens):
        emb = mb.gather(x=table, indices=tokens, axis=0, validate_indices=False,
                  name="embedding")
        pooled = mb.reduce_mean(x=emb, axes=[1], keep_dims=True, name="mean_pool")
        s = mb.reduce_sum(x=mb.mul(x=pooled, y=pooled, name="square"), axes=[-1],
                          keep_dims=True, name="sum_square")
        norm = mb.sqrt(x=mb.add(x=s, y=np.float32(1e-6), name="add_eps"), name="norm")
        return mb.real_div(x=pooled, y=norm, name="normalized")

    return Model("M06", "Embedding: gather, mean pool, L2 normalize", "fp32", 2e-3,
                 [("tokens", (1, 8), np.int32)], reference, build)


# --------------------------------------------------------------------------
# M07 - dynamic shapes
# --------------------------------------------------------------------------

def model_m07() -> Model:
    w = weights(701, (16, 16), 0.2)

    def reference(inputs):
        return np.maximum(inputs["x"] @ w, 0)

    def build(x):
        return mb.relu(x=mb.linear(x=x, weight=lin(w), name="proj"), name="relu")

    return Model("M07", "Dynamic shapes: enumerated input lengths",
                 "fp32", 2e-3, [("x", (1, 16), np.float32)], reference, build,
                 enumerated={"x": [(1, 16), (4, 16), (8, 16)]})


# --------------------------------------------------------------------------
# M08 - precision
# --------------------------------------------------------------------------

def model_m08() -> Model:
    w = weights(801, (64, 64), 0.2)

    def reference(inputs):
        # Computed in float64, rounded once: any fp16 difference belongs to the
        # model, not to the reference.
        return np.maximum(inputs["x"].astype(np.float64) @ w.astype(np.float64), 0).astype(np.float32)

    def build(x):
        return mb.relu(x=mb.linear(x=x, weight=lin(w), name="proj"), name="relu")

    m = Model("M08", "Precision: same graph at fp32, fp16 and int8",
              "fp32", 2e-2, [("x", (1, 64), np.float32)], reference, build)
    m.variants = ["fp16", "int8"]
    return m


# --------------------------------------------------------------------------
# M09 - small language model
# --------------------------------------------------------------------------

LM_VOCAB, LM_SEQ = 24, 8
LM_TOKENS = np.array([[1, 2, 3, 4, 5, 6, 7, 8]], dtype=np.int32)


def model_m09() -> Model:
    table = weights(901, (LM_VOCAB, DIM), 0.4)
    wq, wk, wv, wo = _attention_weights(900, 0.1)
    w1 = weights(906, (DIM, 2 * DIM), 0.1)
    w2 = weights(907, (2 * DIM, DIM), 0.1)
    head = weights(908, (DIM, LM_VOCAB), 0.1)
    gamma = (np.abs(weights(909, (DIM,))) + 0.5).astype(np.float32)
    mask = _mask(LM_SEQ)

    def silu(a):
        return a / (1 + np.exp(-a))

    def reference(_inputs):
        h = table[LM_TOKENS]
        n = _ln(h, gamma)
        q, k, v = n @ wq, n @ wk, n @ wv
        scores = q @ np.ascontiguousarray(k.transpose(0, 2, 1)) / np.sqrt(DIM) + mask
        h = h + (_softmax(scores) @ v) @ wo
        n = _ln(h, gamma)
        h = h + silu(n @ w1) @ w2
        return h @ head

    def build(tokens):
        h = mb.gather(x=table, indices=tokens, axis=0, validate_indices=False,
                  name="embedding")
        n = mb.layer_norm(x=h, axes=[-1], gamma=gamma, name="ln1")
        q = mb.linear(x=n, weight=lin(wq), name="q")
        k = mb.linear(x=n, weight=lin(wk), name="k")
        v = mb.linear(x=n, weight=lin(wv), name="v")
        kt = mb.transpose(x=k, perm=[0, 2, 1], name="kt")
        scores = mb.matmul(x=q, y=kt, name="scores")
        masked = mb.add(x=mb.mul(x=scores, y=np.float32(1.0 / np.sqrt(DIM)), name="scaled"),
                        y=mask, name="masked")
        probs = mb.softmax(x=masked, axis=-1, name="probs")
        attn = mb.linear(x=mb.matmul(x=probs, y=v, name="ctx"), weight=lin(wo), name="out_proj")
        h1 = mb.add(x=h, y=attn, name="residual1")
        n2 = mb.layer_norm(x=h1, axes=[-1], gamma=gamma, name="ln2")
        f1 = mb.silu(x=mb.linear(x=n2, weight=lin(w1), name="fc1"), name="silu")
        h2 = mb.add(x=h1, y=mb.linear(x=f1, weight=lin(w2), name="fc2"), name="residual2")
        return mb.linear(x=h2, weight=lin(head), name="lm_head")

    return Model("M09", "Small language model: prefill over 8 tokens, vocab head",
                 "fp32", 6e-3, [("tokens", (1, LM_SEQ), np.int32)], reference, build)


# --------------------------------------------------------------------------
# M10 - memory scaling
# --------------------------------------------------------------------------

MEMORY_STEPS = [(1, 64, 64), (2, 128, 128), (3, 256, 256), (4, 512, 256), (5, 512, 512)]


def model_m10(step: int, width_in: int, width_out: int) -> tuple[Model, np.ndarray]:
    w = weights(1000 + step, (width_in, width_out), 0.1)
    x = unit_inputs(2000 + step, (1, width_in))

    def reference(inputs):
        return inputs["x"] @ w

    def build(x_):
        return mb.linear(x=x_, weight=lin(w), name="proj")

    model = Model(f"M10", f"Memory scaling step {step}: {width_in}x{width_out} linear",
                  "fp32", 5e-3, [("x", (1, width_in), np.float32)], reference, build)
    model.memory_step = step
    return model, x


# --------------------------------------------------------------------------
# Conversion and emission
# --------------------------------------------------------------------------

def sha256_path(path: Path) -> str:
    h = hashlib.sha256()
    if path.is_dir():
        for child in sorted(p for p in path.rglob("*") if p.is_file()):
            h.update(child.relative_to(path).as_posix().encode())
            h.update(child.read_bytes())
    else:
        h.update(path.read_bytes())
    return h.hexdigest()


def make_program(model: Model):
    """Build a MIL program whose input names are the model's input names.

    MIL takes the input names from the decorated function's parameters, so the
    function is generated rather than written by hand; finished MIL ops are
    named explicitly in the builders above.
    """
    dtype_map = {np.float32: mil_types.fp32, np.int32: mil_types.int32}
    specs = [
        mb.TensorSpec(shape=shape, dtype=dtype_map[dtype])
        for _, shape, dtype in model.inputs
    ]
    params = ", ".join(name for name, _, _ in model.inputs)
    namespace = {"build": model.build}
    exec(f"def _program({params}):\n    return build({params})", namespace)  # noqa: S102
    # The opset must match the deployment target: the iOS17 serialiser writes a
    # `validate_indices` field on gather, and only the iOS17 builder sets it.
    return mb.program(input_specs=specs, opset_version=TARGET)(namespace["_program"])


def input_types(model: Model):
    """Core ML input types, using enumerated shapes where the model asks for them."""
    types = []
    for name, shape, dtype in model.inputs:
        np_dtype = dtype
        enumerated = model.enumerated.get(name)
        if enumerated:
            types.append(ct.TensorType(
                name=name,
                shape=ct.EnumeratedShapes(shapes=[list(s) for s in enumerated]),
                dtype=np_dtype,
            ))
        else:
            types.append(ct.TensorType(name=name, shape=list(shape), dtype=np_dtype))
    return types


def convert(model: Model, out_dir: Path, precision=None, name_suffix="") -> Path:
    program = make_program(model)
    mlmodel = ct.convert(
        program,
        convert_to="mlprogram",
        minimum_deployment_target=TARGET,
        inputs=input_types(model),
        compute_precision=precision or ct.precision.FLOAT32,
        compute_units=ct.ComputeUnit.CPU_ONLY,
    )
    spec = mlmodel.get_spec()
    spec.description.metadata.shortDescription = model.title
    metadata = spec.description.metadata.userDefined
    metadata["research.id"] = model.id
    metadata["research.synthetic"] = "true"

    path = out_dir / f"{model.id}{name_suffix}.mlpackage"
    if path.exists():
        import shutil
        shutil.rmtree(path) if path.is_dir() else path.unlink()
    mlmodel.save(str(path))
    return path


def quantize_int8(package: Path) -> Path:
    """Weight-only int8 quantization, the form Core ML supports without a dataset."""
    model = ct.models.MLModel(str(package), compute_units=ct.ComputeUnit.CPU_ONLY)
    config = ct.optimize.coreml.OptimizationConfig(
        global_config=ct.optimize.coreml.OpLinearQuantizerConfig(
            mode="linear_symmetric", dtype="int8", granularity="per_channel"
        )
    )
    quantized = ct.optimize.coreml.linear_quantize_weights(model, config=config)
    target = package.parent / f"{package.stem}-int8.mlpackage"
    if target.exists():
        import shutil
        shutil.rmtree(target)
    quantized.save(str(target))
    return target


def reference_payload(model: Model, extra_inputs: dict | None = None) -> dict:
    payload = {}
    seeds = {"x": 3001, "image": 3002, "tokens": 3003}
    for i, (name, shape, dtype) in enumerate(model.inputs):
        if name == "tokens":
            payload[name] = (TOKENS if model.id == "M06" else LM_TOKENS).astype(np.float32)
        else:
            payload[name] = unit_inputs(seeds.get(name, 3000) + i, shape)
    if extra_inputs:
        payload.update(extra_inputs)
    outputs = model.reference(payload if payload else {})
    return {"inputs": payload, "outputs": outputs}


def emit(model: Model, out_dir: Path, quiet=False, suffix: str = "") -> dict:
    record = {
        "id": model.id,
        "title": model.title,
        "precision": model.precision,
        "tolerance": model.tolerance,
        "files": [],
    }
    examples = reference_payload(model)

    def build_reference(identifier: str, precision: str) -> dict:
        # The reference carries the variant's own identifier, not the family's.
        # M08-fp16 and M08-int8 are different artefacts with different numerics,
        # and a report that calls all three "M08" makes them impossible to tell
        # apart — and lets a comparison average three models into one.
        return {
            "schema_version": SCHEMA_VERSION,
            "id": identifier,
            "title": model.title,
            "precision": precision,
            "tolerance": model.tolerance,
            "inputs": {k: as_json(v) for k, v in examples["inputs"].items()},
            "outputs": {"output": as_json(examples["outputs"])},
        }

    reference = build_reference(f"{model.id}{suffix}", model.precision)
    ref_path = out_dir / f"{model.id}{suffix}.reference.json"
    ref_path.write_text(json.dumps(reference, indent=1))

    package = convert(model, out_dir, name_suffix=suffix)
    record["files"].append({"path": package.name, "sha256": sha256_path(package),
                            "precision": model.precision})

    for variant in model.variants:
        if variant == "fp16":
            p = convert(model, out_dir, ct.precision.FLOAT16, "-fp16")
            record["files"].append({"path": p.name, "sha256": sha256_path(p), "precision": "fp16"})
            # The variant is the same graph at a lower precision, so the
            # numbers are checked against the same reference, with the same
            # tolerance. Only the identifier and the stated precision differ.
            (out_dir / f"{model.id}-fp16.reference.json").write_text(
                json.dumps(build_reference(f"{model.id}-fp16", "fp16"), indent=1))
        elif variant == "int8":
            p = quantize_int8(package)
            record["files"].append({"path": p.name, "sha256": sha256_path(p), "precision": "int8"})
            (out_dir / f"{model.id}-int8.reference.json").write_text(
                json.dumps(build_reference(f"{model.id}-int8", "int8"), indent=1))

    record["reference"] = ref_path.name
    if not quiet:
        print(f"  {model.id}: {package.name}")
    return record


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="models/generated")
    parser.add_argument("--only", action="append", default=None)
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    builders = {
        "M01": lambda: model_m01()[0],
        "M02": model_m02,
        "M03": model_m03,
        "M04": model_m04,
        "M05": model_m05,
        "M06": model_m06,
        "M07": model_m07,
        "M08": model_m08,
        "M09": model_m09,
    }

    wanted = args.only or list(builders) + ["M10"]
    manifest = {"schema_version": SCHEMA_VERSION, "models": [], "memory_steps": []}

    for key in [k for k in builders if k in wanted]:
        model = builders[key]()
        if not args.quiet:
            print(f"building {model.id}: {model.title}")
        manifest["models"].append(emit(model, out, args.quiet))

    if "M10" in wanted:
        for step, win, wout in MEMORY_STEPS:
            model, _ = model_m10(step, win, wout)
            if not args.quiet:
                print(f"building M10 step {step}: {win}x{wout}")
            record = emit(model, out, args.quiet, suffix=f"-s{step}")
            record["step"] = step
            manifest["memory_steps"].append(record)

    (out / "manifest.json").write_text(json.dumps(manifest, indent=1))
    if not args.quiet:
        print(f"manifest: {out / 'manifest.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
