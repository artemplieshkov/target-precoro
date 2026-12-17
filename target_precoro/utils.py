def resolve_default_values(config: dict, stream_name: str) -> dict:
    res = {}
    default_values = config.get("default_values", [])
    # keep only values for current sink
    sink_default_values = [value for value in default_values if value.get("stream","").lower() == stream_name]
    if sink_default_values:
        for value in sink_default_values:
            field = value.get("field")
            val = value.get("value")
            val_type = value.get("type")
            if field and val and val_type:
                if val_type == "int":
                    val = int(val)
                elif val_type == "float":
                    val = float(val)
                elif val_type in ["bool", "boolean"]:
                    val = bool(val_type)
                res[field] = val
    return res


def pop_option_legal_entity_ids(record: dict) -> list[int | str] | None:
    """Full set of legal entities for an option, without AccountSetup (comma separated).
    "" = every legal entity, missing/null = leave the links as they are.
    An item that is not a whole number is sent as it is, for ms to reject the option."""
    if "legalEntityIds" not in record:
        return None
    value = record.pop("legalEntityIds")
    if value is None or (isinstance(value, float) and value != value):
        return None
    items = value if isinstance(value, (list, tuple)) else str(value).split(",")
    texts = [str(item).strip() for item in items if str(item).strip()]
    ids = [whole_number(text) for text in texts]
    return sorted({id_ for id_ in ids if id_ is not None}) + [text for text, id_ in zip(texts, ids) if id_ is None]


def normalize_custom_field_id(value) -> str | None:
    """The ETL writes 12, "12" or 12.0 (pandas turns an int column with gaps into floats)."""
    custom_field_id = whole_number(value)
    return str(custom_field_id) if custom_field_id is not None and custom_field_id > 0 else None


def whole_number(value) -> int | None:
    """12, "12" and 12.0 are 12; 12.5 or "abc" are not whole numbers."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return int(number) if number.is_integer() else None
