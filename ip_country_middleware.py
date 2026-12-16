from ip_country import get_country_code


class GeoIPMiddleware:

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):

        ip = request.META.get("REMOTE_ADDR", "")

        try:
            country = get_country_code(ip)
        except Exception:
            country = None

        request.geoip_country = country

        request.is_foreign_ip = (
            country is not None and country != "IR"
        )

        request.is_iranian_ip = country == "IR"

        return self.get_response(request)