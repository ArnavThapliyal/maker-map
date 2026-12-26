"""link_confidence from docs/features/03-quick-add-and-collector.md, step 6."""

TWO_WAY = 0.9
ONE_WAY = 0.6
SEARCH_ONLY = 0.3


def link_confidence(site_links_handle: bool, handle_links_site: bool) -> float:
    """Two-way link, one-way link, or a match that only search results support."""
    if site_links_handle and handle_links_site:
        return TWO_WAY
    if site_links_handle or handle_links_site:
        return ONE_WAY
    return SEARCH_ONLY
