def format_datetime(value=None, format="medium", tzinfo=None, locale=None):  # noqa: A002
    return value.strftime("%d %b %Y %H:%M") if value is not None else ""
