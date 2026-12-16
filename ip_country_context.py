def geoip_context(request):
    return {
        "geoip_ip": getattr(request, "geoip_ip", None),
        "geoip_country": getattr(request, "geoip_country", None),
        "is_iranian_ip": getattr(request, "is_iranian_ip", False),
        "is_foreign_ip": getattr(request, "is_foreign_ip", False),
    }