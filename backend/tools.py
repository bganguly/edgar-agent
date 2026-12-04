import re
import httpx
from bs4 import BeautifulSoup

TOOL_DEFINITIONS = [
    {
        "name": "search_edgar",
        "description": (
            "Search SEC EDGAR filings for a given company. "
            "Use form_type='10-K' (default) for annual reports or '10-Q' for quarterly reports. "
            "Returns a list of filing index URLs that can be fetched with fetch_filing."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "company_name": {
                    "type": "string",
                    "description": "The name of the public company to search for (e.g. 'Apple Inc', 'Tesla Inc').",
                },
                "form_type": {
                    "type": "string",
                    "enum": ["10-K", "10-Q"],
                    "description": (
                        "Filing type to search for. '10-K' is the annual report (default). "
                        "'10-Q' is the quarterly report — use this when asked about recent quarterly results, "
                        "revenue, earnings, or any period after the most recent fiscal year end."
                    ),
                },
            },
            "required": ["company_name"],
        },
    },
    {
        "name": "fetch_filing",
        "description": (
            "Fetch and extract narrative text from a SEC EDGAR 10-K filing URL. "
            "Handles Inline XBRL (iXBRL) documents. "
            "Pass an optional 'section' (e.g. 'Item 1A', 'Item 7') to jump directly to that part "
            "instead of returning text from the top of the document."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "description": "The EDGAR filing index URL (returned by search_edgar).",
                },
                "section": {
                    "type": "string",
                    "description": (
                        "Optional section heading to jump to, e.g. 'Item 1A', 'Item 7', 'Item 8'. "
                        "When provided, returns ~8000 chars starting from that section."
                    ),
                },
            },
            "required": ["url"],
        },
    },
]

_HEADERS = {"User-Agent": "edgar-agent research@example.com"}
_MAX_CHARS = 12000
_SECTION_CHARS = 8000
_SEC_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
_ticker_cache: dict[str, str] = {}


_tickers_data: dict = {}


def _load_tickers_data() -> dict:
    global _tickers_data
    if _tickers_data:
        return _tickers_data
    try:
        resp = httpx.get(_SEC_TICKERS_URL, headers=_HEADERS, timeout=15)
        resp.raise_for_status()
        _tickers_data = resp.json()
    except Exception:
        pass
    return _tickers_data


def _resolve_ticker_to_cik(ticker: str) -> str | None:
    """Return numeric CIK string for a ticker symbol, or None if not found."""
    ticker_upper = ticker.upper()
    if ticker_upper in _ticker_cache:
        return _ticker_cache[ticker_upper]
    for entry in _load_tickers_data().values():
        if entry.get("ticker", "").upper() == ticker_upper:
            cik = str(entry["cik_str"])
            _ticker_cache[ticker_upper] = cik
            return cik
    return None


def _resolve_name_to_cik(company_name: str) -> str | None:
    """Return numeric CIK for a company name via the SEC tickers JSON (best-match)."""
    name_lower = company_name.lower()
    best_cik: str | None = None
    best_len = 0
    for entry in _load_tickers_data().values():
        title = entry.get("title", "").lower()
        if name_lower in title and len(title) > best_len:
            best_cik = str(entry["cik_str"])
            best_len = len(title)
        elif title in name_lower and len(title) > best_len:
            best_cik = str(entry["cik_str"])
            best_len = len(title)
    return best_cik


def _get_filings_by_cik(cik: str, form_type: str) -> list[str]:
    """Use data.sec.gov/submissions/ to fetch recent filings for a known CIK."""
    padded = cik.zfill(10)
    resp = httpx.get(
        f"https://data.sec.gov/submissions/CIK{padded}.json",
        headers=_HEADERS,
        timeout=15,
    )
    resp.raise_for_status()
    data = resp.json()
    name = data.get("name", "")
    recent = data.get("filings", {}).get("recent", {})
    forms = recent.get("form", [])
    dates = recent.get("filingDate", [])
    accessions = recent.get("accessionNumber", [])

    results = []
    for i, form in enumerate(forms):
        if form != form_type:
            continue
        acc = accessions[i]
        date = dates[i]
        path = acc.replace("-", "")
        index_url = f"https://www.sec.gov/Archives/edgar/data/{cik}/{path}/{acc}-index.htm"
        results.append(f"- {name} | {form_type} | Filed: {date} | URL: {index_url}")
        if len(results) >= 5:
            break
    return results


def _resolve_cik_via_browse(company_name: str) -> str | None:
    """Find CIK by company name via browse-edgar (handles names not in tickers JSON)."""
    try:
        soup = _browse_edgar(company=company_name, form_type="10-K")
        for row in soup.select("table.tableFile2 tr"):
            cells = row.find_all("td")
            if len(cells) < 2:
                continue
            link = cells[0].find("a")
            if not link:
                continue
            href = link.get("href", "")
            m = re.search(r'[Cc][Ii][Kk]=(\d+)', href)
            if m:
                return m.group(1).lstrip("0") or "0"
        company_span = soup.find("span", class_="companyName")
        if company_span:
            a = company_span.find("a")
            if a:
                m = re.search(r'[Cc][Ii][Kk]=(\d+)', a.get("href", ""))
                if m:
                    return m.group(1).lstrip("0") or "0"
    except Exception:
        pass
    return None


def _normalize_edgar_url(href: str) -> str:
    """Strip the EDGAR inline-XBRL viewer wrapper if present, returning the raw doc URL."""
    # /ix?doc=/Archives/... → https://www.sec.gov/Archives/...
    if "/ix?doc=" in href:
        raw = href.split("/ix?doc=", 1)[1]
        if not raw.startswith("http"):
            raw = "https://www.sec.gov" + raw
        return raw
    return href


_PRIMARY_FORM_TYPES = {"10-K", "10-K/A", "10-Q", "10-Q/A"}


def _resolve_primary_document(index_url: str) -> str:
    """Given a -index.htm URL, fetch the filing index and return the primary HTM document URL."""
    try:
        resp = httpx.get(index_url, headers=_HEADERS, timeout=20, follow_redirects=True)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "lxml")

        for row in soup.select("table tr"):
            cells = row.find_all("td")
            if len(cells) >= 4:
                doc_type = cells[3].get_text(strip=True)
                if doc_type in _PRIMARY_FORM_TYPES:
                    link = cells[2].find("a")
                    if link and link.get("href"):
                        href = link["href"]
                        if href.startswith("/"):
                            href = "https://www.sec.gov" + href
                        return _normalize_edgar_url(href)

        base = index_url.rsplit("/", 1)[0]
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if href.endswith(".htm") and "index" not in href.lower():
                if href.startswith("/"):
                    href = "https://www.sec.gov" + href
                elif not href.startswith("http"):
                    href = base + "/" + href
                return _normalize_edgar_url(href)
    except Exception:
        pass
    return index_url


def _strip_ixbrl(soup: BeautifulSoup) -> None:
    """Remove iXBRL noise in-place, keeping narrative text."""
    # Remove the entire ix:header block (machine-readable XBRL taxonomy links, no human text)
    for tag in soup.find_all(re.compile(r"^ix:header$", re.I)):
        tag.decompose()

    # Remove hidden divs used as XBRL containers (e.g. <div style="display:none">)
    for tag in soup.find_all("div", style=re.compile(r"display\s*:\s*none", re.I)):
        tag.decompose()

    # Unwrap inline XBRL wrapper tags — they surround readable text, so keep contents
    for tag_name in ("ix:nonnumeric", "ix:nonfraction", "ix:continuation", "ix:exclude",
                     "ix:footnote", "ix:relationship", "xbrli:context", "xbrli:unit"):
        for tag in soup.find_all(re.compile(rf"^{re.escape(tag_name)}$", re.I)):
            tag.unwrap()

    # Remove any remaining ix: or xbrl namespace tags that carry no readable text
    for tag in soup.find_all(re.compile(r"^(ix:|xbrli:|link:|label:)", re.I)):
        tag.decompose()


def _extract_text(soup: BeautifulSoup) -> str:
    for tag in soup(["script", "style", "meta", "link"]):
        tag.decompose()
    _strip_ixbrl(soup)
    lines = [ln.strip() for ln in soup.get_text(separator="\n").splitlines() if ln.strip()]
    # Collapse runs of repeated short lines (XBRL artifact: many single-char lines)
    cleaned = []
    for ln in lines:
        if cleaned and len(ln) <= 2 and len(cleaned[-1]) <= 2:
            continue
        cleaned.append(ln)
    return "\n".join(cleaned)


def _find_section(text: str, section: str) -> str:
    """Return text starting from the section body (skips TOC entries)."""
    pattern = re.compile(
        r"(?:^|\n)\s*" + re.escape(section) + r"\b",
        re.IGNORECASE,
    )
    for m in pattern.finditer(text):
        snippet = text[m.start():m.start() + 200].strip()
        lines = [l.strip() for l in snippet.splitlines() if l.strip()]
        # TOC entries: within the first 4 non-empty lines there is a bare page number
        toc_hit = any(re.fullmatch(r"\d{1,3}", ln) for ln in lines[1:4])
        if toc_hit:
            continue
        return text[m.start():][:_SECTION_CHARS]
    # Looser pass: any occurrence not a pure TOC entry
    for m in re.finditer(re.escape(section), text, re.IGNORECASE):
        snippet = text[m.start():m.start() + 200].strip()
        lines = [l.strip() for l in snippet.splitlines() if l.strip()]
        toc_hit = any(re.fullmatch(r"\d{1,3}", ln) for ln in lines[1:4])
        if toc_hit:
            continue
        return text[m.start():][:_SECTION_CHARS]
    return f"Section '{section}' not found in this filing."


def _browse_edgar(company: str = "", cik: str = "", form_type: str = "10-K") -> BeautifulSoup:
    resp = httpx.get(
        "https://www.sec.gov/cgi-bin/browse-edgar",
        params={
            "company": company,
            "CIK": cik,
            "type": form_type,
            "dateb": "",
            "owner": "include",
            "count": "10",
            "search_text": "",
            "action": "getcompany",
        },
        headers=_HEADERS,
        timeout=15,
        follow_redirects=True,
    )
    resp.raise_for_status()
    return BeautifulSoup(resp.text, "lxml")


def _parse_filing_rows(soup: BeautifulSoup, label: str, form_type: str) -> list[str]:
    results = []
    for row in soup.select("table.tableFile2 tr"):
        cells = row.find_all("td")
        if len(cells) < 4:
            continue
        link = cells[1].find("a")
        if not link or not link.get("href"):
            continue
        href = link["href"]
        if not href.startswith("/Archives/"):
            continue
        filing_date = cells[3].get_text(strip=True)
        doc_url = "https://www.sec.gov" + href
        results.append(f"- {label} | {form_type} | Filed: {filing_date} | URL: {doc_url}")
        if len(results) >= 5:
            break
    return results


def _efts_search(company_name: str, form_type: str) -> list[str]:
    """Search via EFTS full-text index; returns filing result lines."""
    resp = httpx.get(
        "https://efts.sec.gov/LATEST/search-index",
        params={
            "q": f'"{company_name}"',
            "_source": "display_names,ciks,file_date,period_ending,adsh,form",
            "forms": form_type,
        },
        headers=_HEADERS,
        timeout=15,
    )
    resp.raise_for_status()
    hits = resp.json().get("hits", {}).get("hits", [])

    seen_adsh: set[str] = set()
    results = []
    for hit in hits:
        src = hit.get("_source", {})
        adsh = src.get("adsh", "")
        if not adsh or adsh in seen_adsh:
            continue
        if src.get("form", "") != form_type:
            continue
        seen_adsh.add(adsh)
        cik = (src.get("ciks") or [""])[0].lstrip("0") or "0"
        path = adsh.replace("-", "")
        index_url = f"https://www.sec.gov/Archives/edgar/data/{cik}/{path}/{adsh}-index.htm"
        results.append(
            f"- {company_name} | {form_type} | Filed: {src.get('file_date','')} | URL: {index_url}"
        )
        if len(results) >= 5:
            break
    return results


def search_edgar(company_name: str, form_type: str = "10-K") -> str:
    try:
        # 1. Resolve CIK: tickers JSON by name, then by ticker, then browse-edgar
        cik = _resolve_name_to_cik(company_name) or _resolve_ticker_to_cik(company_name)
        if not cik:
            cik = _resolve_cik_via_browse(company_name)

        # 2. If CIK known, use authoritative submissions API (always current)
        if cik:
            results = _get_filings_by_cik(cik, form_type)
            if results:
                return "\n".join(results)

        # 3. Fallback: EFTS full-text search
        results = _efts_search(company_name, form_type)
        if results:
            return "\n".join(results)

        # 4. Last resort: browse-edgar by company name
        soup = _browse_edgar(company=company_name, form_type=form_type)
        results = _parse_filing_rows(soup, company_name, form_type)
    except Exception as e:
        return f"EDGAR search failed: {e}"

    if not results:
        return f"No {form_type} filings found for '{company_name}'."
    return "\n".join(results)


def fetch_filing(url: str, section: str | None = None) -> str:
    # If given an index page, resolve to the primary document first
    if url.endswith("-index.htm") or url.endswith("-index.html") or "index" in url.split("/")[-1].lower():
        url = _resolve_primary_document(url)

    try:
        resp = httpx.get(url, headers=_HEADERS, timeout=30, follow_redirects=True)
        resp.raise_for_status()
    except Exception as e:
        return f"Failed to fetch filing: {e}"

    content_type = resp.headers.get("content-type", "")
    if "html" in content_type or url.lower().endswith((".htm", ".html")):
        soup = BeautifulSoup(resp.text, "lxml")
        text = _extract_text(soup)
    else:
        text = resp.text

    if section:
        return _find_section(text, section)

    return text[:_MAX_CHARS] if len(text) > _MAX_CHARS else text


def execute_tool(tool_name: str, tool_input: dict) -> str:
    if tool_name == "search_edgar":
        return search_edgar(tool_input["company_name"], tool_input.get("form_type", "10-K"))
    elif tool_name == "fetch_filing":
        return fetch_filing(tool_input["url"], tool_input.get("section"))
    else:
        return f"Unknown tool: {tool_name}"
