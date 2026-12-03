from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

router = APIRouter(tags=["seo"])


class SeoDocumentRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    tenant_slug: str = Field(..., min_length=1, max_length=160)
    locale_slug: str = Field(..., min_length=1, max_length=160)
    service_slug: str = Field(..., min_length=1, max_length=160)


class SeoDocumentResponse(BaseModel):
    tenant_slug: str
    locale_slug: str
    service_slug: str
    headline: str
    summary: str
    deliverables: list[str]


def _humanize_slug(slug: str) -> str:
    parts = [segment for segment in slug.replace("_", "-").split("-") if segment]
    return " ".join(part.capitalize() for part in parts)


@router.post("/seo/document", response_model=SeoDocumentResponse)
async def create_seo_document(payload: SeoDocumentRequest) -> SeoDocumentResponse:
    brand = _humanize_slug(payload.tenant_slug) or "AgenticFlow"
    locale = _humanize_slug(payload.locale_slug) or "Regional Hub"
    service = _humanize_slug(payload.service_slug) or "Workflow Automation"

    return SeoDocumentResponse(
        tenant_slug=payload.tenant_slug,
        locale_slug=payload.locale_slug,
        service_slug=payload.service_slug,
        headline=f"{service} in {locale} — {brand}",
        summary=(
            f"Programmatic local SEO document for {brand} targeting "
            f"{locale} buyers searching for {service}."
        ),
        deliverables=[
            f"Localized search landing architecture for {service} in {locale}",
            "Grounded knowledge-base chat with quote & booking micro-widgets",
            "Optimistic lead transitions with pre-send suppression checks",
        ],
    )