from django.core.management.base import BaseCommand

from ads.models import Category, City

CITIES = [
    'تهران',
    'کرج',
    'اصفهان',
    'شیراز',
    'مشهد',
    'تبریز',
    'اهواز',
    'قم',
    'کرمانشاه',
    'رشت',
]

CATEGORIES = {
    'املاک': ['فروش مسکونی', 'اجاره مسکونی', 'فروش اداری و تجاری'],
    'وسایل نقلیه': ['خودرو', 'موتورسیکلت', 'دوچرخه'],
    'کالای دیجیتال': ['موبایل', 'لپ‌تاپ', 'کنسول بازی'],
    'خانه و آشپزخانه': ['لوازم خانگی برقی', 'مبلمان', 'ظروف'],
    'خدمات': ['آموزشی', 'پذیرایی و مراسم', 'حمل و نقل'],
    'وسایل شخصی': ['کیف و کفش', 'لباس', 'زیورآلات'],
    'سرگرمی و فراغت': ['دوچرخه و اسکیت', 'آلات موسیقی', 'کتاب و مجله'],
    'اجتماعی': ['رویداد', 'داوطلبانه'],
}


class Command(BaseCommand):
    help = 'Seed the city and category lookup tables.'

    def handle(self, *args, **options):
        created_cities = 0
        for name in CITIES:
            _, created = City.objects.get_or_create(name=name)
            created_cities += int(created)

        created_categories = 0
        for parent_name, children in CATEGORIES.items():
            parent, created = Category.objects.get_or_create(
                name=parent_name,
                parent=None,
            )
            created_categories += int(created)
            for child_name in children:
                _, child_created = Category.objects.get_or_create(
                    name=child_name,
                    parent=parent,
                )
                created_categories += int(child_created)

        self.stdout.write(
            self.style.SUCCESS(
                f'Seed complete. New cities: {created_cities}. '
                f'New categories: {created_categories}.'
            )
        )
