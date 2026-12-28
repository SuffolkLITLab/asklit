"""Convert legacy participant reading links to safe editable Markdown."""

from urllib.parse import urlsplit


def reading_links_markdown(readings):
    lines = []
    for reading in readings:
        label = str(reading["label"]).replace("\\", "\\\\").replace("[", "\\[").replace("]", "\\]")
        label = " ".join(label.splitlines())
        # Angle-delimited Markdown destinations also preserve parentheses in URLs.
        url = str(reading["url"])
        parts = urlsplit(url)
        if parts.scheme.lower() not in {"http", "https"} or not parts.hostname:
            raise ValueError("Reading links must be absolute HTTP or HTTPS URLs.")
        url = url.replace("<", "%3C").replace(">", "%3E")
        lines.append(f"- [{label}](<{url}>)")
    return "Read or review:\n" + "\n".join(lines) if lines else ""
