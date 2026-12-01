"""Shared strict JSON decoding for persisted and wire metadata."""


def unique_object(pairs):
    body = {}
    for key, value in pairs:
        if key in body:
            raise ValueError("duplicate metadata key")
        body[key] = value
    return body
