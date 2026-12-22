#!/usr/bin/env python3
"""Cross-field checks for the sample-app chart values.

Helm already validates values against charts/sample-app/values.schema.json
on lint/template/install, which catches typos and out-of-range scalars.
What a JSON schema cannot say is how fields relate to each other, and those
are the mistakes that actually bite in production:

- a PodDisruptionBudget whose minAvailable meets or exceeds the replica
  floor, so voluntary disruptions (node drains, upgrades) can never proceed;
- an HPA with minReplicas above maxReplicas;
- resource requests above limits, which the API server rejects late;
- an enabled Ingress with no host, or a floating ``latest`` image tag,
  which makes the Argo CD diff meaningless because the tag never changes.

Run it against every environment before merging a values change:

    python3 tools/validate_values.py            # default + dev + prod
    python3 tools/validate_values.py environments/prod/values.yaml

Exit code is non-zero if any environment fails. Requires PyYAML.
"""

from __future__ import annotations

import copy
import pathlib
import re
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_VALUES = ROOT / "charts" / "sample-app" / "values.yaml"
ENVIRONMENTS = ["environments/dev/values.yaml", "environments/prod/values.yaml"]


def deep_merge(base: dict, override: dict) -> dict:
    """Merge override onto base the way Helm merges -f files (maps merge,
    scalars and lists replace)."""
    merged = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = copy.deepcopy(value)
    return merged


def parse_cpu(value) -> float:
    """CPU quantity to cores: '500m' -> 0.5, '1' -> 1.0, 2 -> 2.0."""
    text = str(value).strip()
    if text.endswith("m"):
        return float(text[:-1]) / 1000
    return float(text)


_MEMORY_UNITS = {
    "Ki": 1024,
    "Mi": 1024**2,
    "Gi": 1024**3,
    "Ti": 1024**4,
    "K": 1000,
    "M": 1000**2,
    "G": 1000**3,
    "T": 1000**4,
}


def parse_memory(value) -> float:
    """Memory quantity to bytes: '256Mi', '1Gi', '512M', plain bytes."""
    text = str(value).strip()
    match = re.fullmatch(r"([0-9]*\.?[0-9]+)([A-Za-z]{0,2})", text)
    if not match:
        raise ValueError(f"unparsable memory quantity: {value!r}")
    number, suffix = match.groups()
    if suffix and suffix not in _MEMORY_UNITS:
        raise ValueError(f"unknown memory suffix in {value!r}")
    return float(number) * _MEMORY_UNITS.get(suffix, 1)


def replica_floor(values: dict) -> int:
    """Fewest pods that can be running: HPA minimum when autoscaling,
    otherwise the fixed replicaCount."""
    autoscaling = values.get("autoscaling", {})
    if autoscaling.get("enabled"):
        return int(autoscaling["minReplicas"])
    return int(values["replicaCount"])


def check(values: dict) -> list[str]:
    errors: list[str] = []

    image = values.get("image", {})
    if str(image.get("tag", "")).lower() == "latest":
        errors.append(
            "image.tag is 'latest': pin a version so the GitOps diff "
            "shows what actually changed"
        )

    autoscaling = values.get("autoscaling", {})
    if autoscaling.get("enabled") and (
        autoscaling["minReplicas"] > autoscaling["maxReplicas"]
    ):
        errors.append(
            f"autoscaling.minReplicas ({autoscaling['minReplicas']}) is "
            f"above maxReplicas ({autoscaling['maxReplicas']})"
        )

    pdb = values.get("podDisruptionBudget", {})
    if pdb.get("enabled") and isinstance(pdb.get("minAvailable"), int):
        floor = replica_floor(values)
        if pdb["minAvailable"] >= floor:
            errors.append(
                f"podDisruptionBudget.minAvailable ({pdb['minAvailable']}) "
                f"must stay below the replica floor ({floor}), otherwise "
                "node drains and voluntary disruptions can never proceed"
            )

    resources = values.get("resources", {})
    requests, limits = resources.get("requests", {}), resources.get("limits", {})
    for name, parser in (("cpu", parse_cpu), ("memory", parse_memory)):
        if name in requests and name in limits:
            try:
                if parser(requests[name]) > parser(limits[name]):
                    errors.append(
                        f"resources.requests.{name} ({requests[name]}) is "
                        f"above limits.{name} ({limits[name]})"
                    )
            except ValueError as exc:
                errors.append(str(exc))

    ingress = values.get("ingress", {})
    if ingress.get("enabled") and not str(ingress.get("host", "")).strip():
        errors.append("ingress.enabled is true but ingress.host is empty")

    return errors


def load_environment(override_path: pathlib.Path | None) -> dict:
    values = yaml.safe_load(DEFAULT_VALUES.read_text())
    if override_path is not None:
        override = yaml.safe_load(override_path.read_text()) or {}
        values = deep_merge(values, override)
    return values


def main(argv: list[str]) -> int:
    targets: list[tuple[str, pathlib.Path | None]] = []
    if argv:
        targets = [(arg, ROOT / arg) for arg in argv]
    else:
        targets = [("default", None)] + [(env, ROOT / env) for env in ENVIRONMENTS]

    failed = False
    for label, path in targets:
        errors = check(load_environment(path))
        if errors:
            failed = True
            for error in errors:
                print(f"{label}: ERROR: {error}")
        else:
            print(f"{label}: ok")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
