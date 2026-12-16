from functools import lru_cache
from pathlib import Path
from ipaddress import ip_address

import maxminddb
from django.conf import settings


DB_PATH = (
    Path(settings.BASE_DIR)
    / "geoip"
    / "dbip-country-lite.mmdb"
)


@lru_cache(maxsize=1)
def get_reader():
    return maxminddb.open_database(str(DB_PATH))


@lru_cache(maxsize=10000)
def get_country_code(ip):
    try:
        ip = str(ip_address(str(ip).strip()))

        if not ip_address(ip).is_global:
            return None

        record = get_reader().get(ip) or {}

        country = record.get("country") or {}

        return country.get("iso_code")

    except (ValueError, OSError):
        return None


def is_iranian_ip(ip):
    return get_country_code(ip) == "IR"


def is_foreign_ip(ip):
    country = get_country_code(ip)
    return country is not None and country != "IR"


def is_foreign_request(request):
    ip = request.META.get("REMOTE_ADDR", "")
    return is_foreign_ip(ip)