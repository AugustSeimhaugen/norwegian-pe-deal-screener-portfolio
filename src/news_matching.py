"""Deterministic identity hints, never news sentiment or claim verification."""

import re
import unicodedata
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from src.news_models import Article, CompanyIdentity, Match
from src.news_policy import LEGAL_SUFFIXES


def normalized_text(value: str) -> str:
    text = unicodedata.normalize("NFKC", value).casefold()
    return " ".join(re.sub(r"[^\w]+|_+", " ", text).split())


def phrase_in(phrase: str, text: str) -> bool:
    return bool(phrase) and f" {phrase} " in f" {text} "


def normalize_url(url: str) -> str:
    try:
        parts = urlsplit(url)
        if parts.scheme.lower() not in ("https", "http") or not parts.hostname or parts.username or parts.password:
            raise ValueError("Only public HTTP(S) article links are supported.")
        if any(ord(c) < 33 for c in url):
            raise ValueError("Invalid article URL.")
        port = parts.port
    except ValueError:
        raise ValueError("Invalid article URL.") from None
    host = parts.hostname.lower()
    if ":" in host:
        host = f"[{host}]"
    netloc = host + (f":{port}" if port else "")
    query = urlencode([(key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True)
                       if not key.lower().startswith("utm_") and key.lower() not in ("fbclid", "gclid")])
    return urlunsplit((parts.scheme.lower(), netloc, parts.path, query, ""))


def _domain(website: str) -> str:
    try:
        host = urlsplit(website if "://" in website else "https://" + website).hostname or ""
        return host.lower().removeprefix("www.")
    except ValueError:
        return ""


def _mentions_domain(text: str, website: str) -> bool:
    expected = _domain(website)
    if not expected or "." not in expected:
        return False
    # Parse entire hostname, so nordvik.no.evil.com is not corroboration.
    candidates = re.findall(r"(?<![\w@.-])(?:https?://)?(?:[\w-]+\.)+[a-zA-Z]{2,}(?:/[^\s]*)?", text)
    return any(_domain(value) == expected for value in candidates)


def match_company(company: CompanyIdentity, article: Article) -> Match:
    fields = (article.title, article.description)
    texts = tuple(normalized_text(field) for field in fields)
    legal = normalized_text(company.name)
    alias = normalized_text(company.alias) if company.alias_provenance else ""
    legal_hit = any(phrase_in(legal, text) for text in texts)
    alias_hit = any(phrase_in(alias, text) for text in texts)
    base = legal.split()
    if base and base[-1] in LEGAL_SUFFIXES:
        base.pop()
    base_hit = any(phrase_in(" ".join(base), text) for text in texts)
    # Contextual identifiers only. Multiple labelled entities cannot be attributed
    # safely from an excerpt, so remain possible rather than auto-confirmed.
    identifiers = set()
    for field in fields:
        for value in re.findall(r"\b(?:org\.?\s*nr\.?|organisasjonsnummer)\s*:?\s*([0-9]{3}\s?[0-9]{3}\s?[0-9]{3})(?!\d)", field, re.I):
            identifiers.add(re.sub(r"\s", "", value))
    if identifiers == {company.org_number}:
        return Match("identifier", "labelled_org_number", "Exact labelled organisation number in returned text.")
    if identifiers and (legal_hit or alias_hit or base_hit or company.org_number in identifiers):
        return Match("possible", "conflicting_identifiers", "Different or multiple legal entities mentioned; check association.")
    if alias_hit and company.ambiguous_alias:
        return Match("possible", "shared_alias", "Alias may refer to a group or another company.")
    locality = normalized_text(company.municipality)
    # Name-internal locality is not independent corroboration.
    location_hit = bool(locality and not phrase_in(locality, legal) and not phrase_in(locality, alias)
                        and any(phrase_in(locality, text) for text in texts))
    domain_hit = any(_mentions_domain(field, company.website) for field in fields)
    if (legal_hit or alias_hit) and (location_hit or domain_hit):
        reason = "Exact legal name" if legal_hit else "User-approved alias"
        reason += " plus " + ("official website domain" if domain_hit else "registered municipality")
        return Match("likely", "name_with_discriminator", reason + " in returned text; claims unverified.")
    if legal_hit or alias_hit or base_hit:
        return Match("possible", "name_only", "Name match without sufficient independent identity evidence.")
    return Match("unsupported", "no_identity_evidence", "No supported company identity match in returned text.")
