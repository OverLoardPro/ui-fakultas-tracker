from django.conf import settings


def site(request):
    brand_main, brand_accent = settings.SITE_BRAND
    return {
        "site_brand_main": brand_main,
        "site_brand_accent": brand_accent,
        "site_name": f"{brand_main}{brand_accent}",
        "site_tagline": settings.SITE_TAGLINE,
    }
