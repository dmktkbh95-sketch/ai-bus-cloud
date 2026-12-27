"""Pure user style selection; no authority or persistence."""


def explicit_conversation_style(requested, current):
    """Trim an explicit plain-string style, otherwise preserve current."""
    if type(requested) is str:
        stripped = requested.strip()
        if stripped:
            return stripped
    return current
