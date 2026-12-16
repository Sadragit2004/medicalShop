def geoip_context(request):
    return {
        "is_foreign_ip": getattr(
            request, "is_foreign_ip", False
        ),
        "is_iranian_ip": getattr(
            request, "is_iranian_ip", False
        ),
        "geoip_country": getattr(
            request, "geoip_country", None
        ),
    }