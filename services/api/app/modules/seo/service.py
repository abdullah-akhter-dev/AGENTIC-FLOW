import re
from datetime import datetime, timezone
from html import escape
from uuid import UUID
from xml.etree.ElementTree import Element, SubElement, tostring

from pydantic import BaseModel, ConfigDict, Field, field_validator


class LocalSeoTarget(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    tenant_id: UUID
    tenant_slug: str = Field(min_length=1, max_length=120)
    brand_name: str = Field(min_length=1, max_length=160)
    canonical_base_url: str = Field(min_length=8, max_length=300)
    locale_slug: str = Field(min_length=1, max_length=160)
    locale_display_name: str = Field(min_length=1, max_length=160)
    service_slug: str = Field(min_length=1, max_length=160)
    service_display_name: str = Field(min_length=1, max_length=160)
    service_summary: str = Field(min_length=10, max_length=1200)
    updated_at: datetime

    @field_validator("canonical_base_url")
    @classmethod
    def validate_base_url(cls, value: str) -> str:
        trimmed = value.strip().rstrip("/")
        if not (trimmed.startswith("https://") or trimmed.startswith("http://")):
            raise ValueError("canonical_base_url must start with http:// or https://")
        return trimmed


class ProgrammaticSeoDocument(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    canonical_url: str
    title: str
    meta_description: str
    heading_h1: str
    body_paragraphs: list[str]
    json_ld: dict[str, object]
    cache_control_header: str


_SLUG_TOKEN_PATTERN = re.compile(r"[^a-z0-9]+")


def normalize_slug_segment(raw_value: str) -> str:
    collapsed = _SLUG_TOKEN_PATTERN.sub("-", raw_value.strip().lower()).strip("-")
    if not collapsed:
        raise ValueError("Slug segment must contain alphanumeric characters")
    return collapsed


def build_programmatic_seo_path(tenant_slug: str, locale_slug: str, service_slug: str) -> str:
    t_slug = normalize_slug_segment(tenant_slug)
    l_slug = normalize_slug_segment(locale_slug)
    s_slug = normalize_slug_segment(service_slug)
    return f"/seo/{t_slug}/{l_slug}/{s_slug}"


def build_json_ld_payload(target: LocalSeoTarget, canonical_url: str) -> dict[str, object]:
    return {
        "@context": "https://schema.org",
        "@type": "Service",
        "name": f"{target.service_display_name} in {target.locale_display_name}",
        "description": target.service_summary,
        "provider": {
            "@type": "Organization",
            "name": target.brand_name,
            "url": target.canonical_base_url,
        },
        "areaServed": {
            "@type": "Place",
            "name": target.locale_display_name,
        },
        "url": canonical_url,
    }


def generate_programmatic_seo_document(
    target: LocalSeoTarget,
    s_maxage_seconds: int = 3600,
    stale_while_revalidate_seconds: int = 86400,
) -> ProgrammaticSeoDocument:
    if s_maxage_seconds <= 0 or stale_while_revalidate_seconds < 0:
        raise ValueError("Invalid cache TTL values")

    path = build_programmatic_seo_path(
        tenant_slug=target.tenant_slug,
        locale_slug=target.locale_slug,
        service_slug=target.service_slug,
    )
    canonical_url = f"{target.canonical_base_url}{path}"
    title = f"{target.service_display_name} — {target.locale_display_name} | {target.brand_name}"
    meta_description = (
        f"{target.brand_name} delivers {target.service_display_name} for "
        f"{target.locale_display_name}. {target.service_summary[:140]}"
    ).strip()
    heading_h1 = f"{target.service_display_name} for {target.locale_display_name}"

    paragraphs = [
        f"{target.brand_name} provides structured {target.service_display_name.lower()} tailored to organizations operating in {target.locale_display_name}.",
        target.service_summary,
        f"Requests originating from {target.locale_display_name} route directly into verified knowledge-base intake and deterministic qualification workflows.",
    ]

    return ProgrammaticSeoDocument(
        canonical_url=canonical_url,
        title=title,
        meta_description=meta_description,
        heading_h1=heading_h1,
        body_paragraphs=paragraphs,
        json_ld=build_json_ld_payload(target=target, canonical_url=canonical_url),
        cache_control_header=(
            f"public, s-maxage={s_maxage_seconds}, "
            f"stale-while-revalidate={stale_while_revalidate_seconds}"
        ),
    )


def build_xml_sitemap(targets: list[LocalSeoTarget]) -> str:
    urlset = Element(
        "urlset",
        {"xmlns": "http://www.sitemaps.org/schemas/sitemap/0.9"},
    )

    for target in targets:
        path = build_programmatic_seo_path(
            tenant_slug=target.tenant_slug,
            locale_slug=target.locale_slug,
            service_slug=target.service_slug,
        )
        loc_value = f"{target.canonical_base_url}{path}"
        lastmod_iso = (
            target.updated_at.astimezone(timezone.utc)
            if target.updated_at.tzinfo is not None
            else target.updated_at.replace(tzinfo=timezone.utc)
        ).strftime("%Y-%m-%dT%H:%M:%SZ")

        url_el = SubElement(urlset, "url")
        loc_el = SubElement(url_el, "loc")
        loc_el.text = escape(loc_value)
        lastmod_el = SubElement(url_el, "lastmod")
        lastmod_el.text = lastmod_iso
        changefreq_el = SubElement(url_el, "changefreq")
        changefreq_el.text = "weekly"

    xml_bytes = tostring(urlset, encoding="utf-8", xml_declaration=True)
    return xml_bytes.decode("utf-8")