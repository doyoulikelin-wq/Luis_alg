"""Request parser shared by the production Blessed gateway and the offline example.

Extracted from blessed-gateway-2.1; deployment and transport are independent.
"""
import json

MAX_REQUEST_BYTES = 131_072


class RequestError(ValueError):
    pass


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise RequestError("duplicate_json_key")
        result[key] = value
    return result


def reject_constant(_):
    raise RequestError("nonfinite_json_number")


def parse_request(raw: bytes) -> dict:
    """Validate transport shape only; original core owns all rule validation."""
    if len(raw) > MAX_REQUEST_BYTES:
        raise RequestError("request_too_large")
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object,
                           parse_constant=reject_constant)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as error:
        raise RequestError("invalid_json") from error
    if not isinstance(value, dict):
        raise RequestError("unsupported_schema")
    if value.get("schema") == "gx-universal-input-2.1":
        allowed = {"schema", "input_origin", "pillars", "samples", "birth", "observations",
                   "k", "action_scope", "zi_mode"}
        if set(value) - allowed:
            raise RequestError("unexpected_fields")
        for collection in ("samples", "observations"):
            if collection in value and (not isinstance(value[collection], list) or len(value[collection]) > 32):
                raise RequestError("at_most_32_samples_required")
        # The pinned backend validates both request modes and their nested fields.
        return value
    if value.get("schema") != "core-yongshen-input-0.1":
        raise RequestError("unsupported_schema")
    if set(value) - {"schema", "input_origin", "pillars", "samples", "locations"}:
        raise RequestError("unexpected_fields")
    if value.get("input_origin") not in ("external_pillars", "constructed_test"):
        raise RequestError("explicit_input_origin_required")
    natal = value.get("pillars")
    if not isinstance(natal, dict) or set(natal) != {"year", "month", "day", "hour"}:
        raise RequestError("four_natal_pillars_required")
    if any(not isinstance(p, str) or len(p) != 2 for p in natal.values()):
        raise RequestError("invalid_pillar_shape")
    samples = value.get("samples")
    if not isinstance(samples, list) or len(samples) > 32:
        raise RequestError("at_most_32_samples_required")
    for sample in samples:
        if not isinstance(sample, dict) or set(sample) != {"at", "pillars"} or not isinstance(sample["at"], str):
            raise RequestError("invalid_sample_shape")
        pillars = sample["pillars"]
        if not isinstance(pillars, dict) or set(pillars) != {"luck", "year", "month", "day", "hour"}:
            raise RequestError("five_flow_pillars_required")
        if any(not isinstance(p, str) or len(p) != 2 for p in pillars.values()):
            raise RequestError("invalid_flow_pillar_shape")
    locations = value.get("locations")
    if locations is not None and (not isinstance(locations, dict)
                                  or set(locations) != {"birth", "current"}
                                  or any(not isinstance(v, str) for v in locations.values())):
        raise RequestError("invalid_location_shape")
    return value
