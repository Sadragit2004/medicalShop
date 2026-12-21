import re

from django.db import migrations, models


BOT_RE = re.compile(
    r"("
    r"googlebot|google-inspectiontool|googleother|adsbot-google|mediapartners-google|"
    r"bingbot|bingpreview|adidxbot|msnbot|"
    r"yandex|baiduspider|duckduckbot|slurp|yahoo! slurp|"
    r"ahrefsbot|semrushbot|mj12bot|dotbot|petalbot|bytespider|"
    r"applebot|facebookexternalhit|facebookbot|twitterbot|linkedinbot|"
    r"telegrambot|whatsapp|discordbot|slackbot|pinterestbot|"
    r"gptbot|chatgpt-user|claudebot|claude-web|perplexitybot|ccbot|"
    r"bot\b|crawler|spider|crawl|scrapy|headlesschrome|phantomjs|"
    r"python-requests|python-urllib|aiohttp|httpx|curl/|wget/|"
    r"go-http-client|java/|okhttp|axios/|postmanruntime|insomnia|"
    r"uptimerobot|pingdom|statuscake|newrelic|datadog|"
    r"lighthouse|pagespeed|gtmetrix"
    r")",
    re.IGNORECASE,
)


def detect_device(ua):
    ua = (ua or "").lower()
    if not ua:
        return "other"
    if (
        "ipad" in ua
        or "tablet" in ua
        or "playbook" in ua
        or "silk" in ua
        or "nexus 7" in ua
        or "nexus 9" in ua
        or "sm-t" in ua
        or ("android" in ua and "mobile" not in ua)
    ):
        return "tablet"
    if any(
        k in ua
        for k in (
            "mobile", "iphone", "ipod", "android", "windows phone",
            "blackberry", "opera mini", "opera mobi", "iemobile", "webos", "fennec",
        )
    ):
        return "mobile"
    if any(k in ua for k in ("windows nt", "macintosh", "mac os x", "x11", "linux", "cros")):
        return "desktop"
    return "other"


def backfill_visitor_flags(apps, schema_editor):
    UniqueVisit = apps.get_model("main", "UniqueVisit")
    for visit in UniqueVisit.objects.all().only("id", "user_agent", "device_type", "is_bot").iterator():
        ua = visit.user_agent or ""
        short = ua[:64]
        if BOT_RE.search(ua):
            # ربات‌های قبلی از بازدیدکنندگان واقعی جدا شوند
            UniqueVisit.objects.filter(pk=visit.pk).update(is_bot=True, device_type="other")
        else:
            UniqueVisit.objects.filter(pk=visit.pk).update(device_type=detect_device(ua), is_bot=False)


class Migration(migrations.Migration):

    dependencies = [
        ('main', '0009_alter_banner_imagename_alter_slidermain_imagename_and_more'),
    ]

    operations = [
        migrations.AddField(
            model_name='uniquevisit',
            name='device_type',
            field=models.CharField(choices=[('mobile', 'موبایل'), ('tablet', 'تبلت'), ('desktop', 'کامپیوتر'), ('other', 'سایر')], default='other', max_length=10, verbose_name='نوع دستگاه'),
        ),
        migrations.AddField(
            model_name='uniquevisit',
            name='is_bot',
            field=models.BooleanField(db_index=True, default=False, verbose_name='ربات / خزنده'),
        ),
        migrations.RunPython(backfill_visitor_flags, migrations.RunPython.noop),
    ]
