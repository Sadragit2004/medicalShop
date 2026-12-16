import logging
from ipaddress import ip_address

from ip_country import get_country_code

logger = logging.getLogger(__name__)


class GeoIPMiddleware:

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):

        client_ip = self.get_client_ip(request)

        country = None

        if client_ip:
            try:
                country = get_country_code(client_ip)
            except Exception:
                logger.exception("GeoIP detection failed")

        request.geoip_ip = client_ip
        request.geoip_country = country

        request.is_iranian_ip = country == "IR"

        request.is_foreign_ip = (
            country is not None and country != "IR"
        )

        return self.get_response(request)

    @staticmethod
    def get_client_ip(request):

        raw_ip = (
            request.META.get("HTTP_X_REAL_IP")
            or request.META.get("REMOTE_ADDR")
        )

        try:
            parsed_ip = ip_address(str(raw_ip).strip())

            if not parsed_ip.is_global:
                return None

            return str(parsed_ip)

        except (ValueError, TypeError):
            return None