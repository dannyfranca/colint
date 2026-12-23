import json
from importlib.resources import files


def html(plan: dict, title: str) -> str:
    """One HTML file that shows a plan without a server or a network."""
    # The payload is inside a script element, so `</script>` must not appear in it.
    data = json.dumps({"title": title, **plan}).replace("<", "\\u003c")
    template = files(__package__).joinpath("page.html").read_text(encoding="utf-8")
    return template.replace("__DATA__", data)
