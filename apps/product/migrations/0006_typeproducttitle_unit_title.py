from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('product', '0005_category_is_mainpage_alter_brand_description_and_more'),
    ]

    operations = [
        migrations.AddField(
            model_name='typeproducttitle',
            name='unit_title',
            field=models.CharField(
                blank=True,
                help_text='کلمه‌ای که به جای «عدد» در صفحه محصول نمایش داده می‌شود؛ مثلاً: عدد، قرص، شیشه، دانه. اگر خالی باشد «عدد» نمایش داده می‌شود.',
                max_length=100,
                null=True,
                verbose_name='کلمه به نام عدد',
            ),
        ),
    ]
