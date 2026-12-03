"""Order/length-independent JSON type fingerprint, including nested heterogeneous arrays.

Object entries inside a list are merged by field/type union recursively, so adding
another Binance symbol with a subset of already-seen filter types does not alert.
New keys or new field types anywhere in a nested array remain detectable.
"""
import hashlib
import json


def _key(tree):
    return json.dumps(tree, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _merge(a, b):
    if a == b:
        return a
    if a[0] == b[0] == "object":
        aa = dict(a[1]); bb = dict(b[1])
        return ["object", [[k, _merge(aa[k], bb[k]) if k in aa and k in bb
                             else aa.get(k, bb.get(k))]
                            for k in sorted(set(aa) | set(bb))]]
    if a[0] == b[0] == "array":
        if not a[1]:
            return b
        if not b[1]:
            return a
        return ["array", [_merge(a[1][0], b[1][0])]]
    choices = []
    for x in (a, b):
        choices.extend(x[1] if x[0] == "oneOf" else [x])
    return ["oneOf", [json.loads(k) for k in sorted({_key(x) for x in choices})]]


def type_tree(obj):
    if obj is None:
        return ["null"]
    if isinstance(obj, bool):
        return ["boolean"]
    if isinstance(obj, (float, int)):
        return ["number"]
    if isinstance(obj, str):
        return ["string"]
    if isinstance(obj, dict):
        return ["object", [[k, type_tree(v)] for k, v in sorted(obj.items())]]
    if isinstance(obj, list):
        if not obj:
            return ["array", []]
        forms = sorted({_key(type_tree(v)) for v in obj})
        merged = json.loads(forms[0])
        for s in forms[1:]:
            merged = _merge(merged, json.loads(s))
        return ["array", [merged]]
    raise TypeError(f"Unsupported JSON type: {type(obj)}")


def fingerprint(obj) -> str:
    return hashlib.sha256(_key(type_tree(obj)).encode("utf-8")).hexdigest()
