import html
from urllib.parse import urlparse


def escape_html(value):
    return html.escape(str(value or ""), quote=True)


def is_safe_url(url):
    if not url:
        return False

    parsed = urlparse(str(url))
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def safe_url(url):
    return str(url) if is_safe_url(url) else ""


def chat_input(*, disabled=False):
    import streamlit as st

    # Streamlit uses the same string for the accessible name and the hint.
    st.html("<style>[data-testid='stChatInput'] textarea::placeholder { opacity: 0; }</style>")
    return st.chat_input(disabled=disabled)
