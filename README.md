# دیوار — تمرین سوم برنامه‌سازی وب

بک‌اند سامانه آگهی شبیه دیوار با Django، Django REST Framework و SQLite.

فازبندی کار در [`PHASES.md`](PHASES.md) آمده است.

## پیش‌نیاز

- Python 3.12+

## نصب و اجرا

در PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python manage.py migrate
python manage.py seed_lookups
python manage.py runserver
```

دستور `seed_lookups` شهرها و دسته‌بندی‌ها را آماده می‌کند و اجرای دوباره‌اش داده تکراری نمی‌سازد.

جدول دسترسی آگهی در انتظار بررسی در [`ACCESS.md`](ACCESS.md) آمده است.

## ساخت حساب مدیر

ثبت‌نام عمومی همیشه کاربر عادی می‌سازد. ارسال `role` در درخواست ثبت‌نام نادیده گرفته می‌شود.

حساب مدیر فقط با این دستور ساخته می‌شود:

```powershell
python manage.py create_admin --username admin --password AdminPass123 --display-name Admin
```

## ورود و ارسال توکن

1. `POST /api/auth/login/` با `username` و `password`
2. مقدار `token` را از پاسخ بردارید
3. در درخواست‌های بعدی این هدر را بفرستید:

```http
Authorization: Bearer <token>
```

هر ورود یک توکن جدید می‌سازد. توکن‌های قبلی همان حساب تا زمان ابطال معتبر می‌مانند.

## مستندات API

- Swagger: [http://127.0.0.1:8000/api/docs/](http://127.0.0.1:8000/api/docs/)
- OpenAPI schema: [http://127.0.0.1:8000/api/schema/](http://127.0.0.1:8000/api/schema/)
- Health check: [http://127.0.0.1:8000/api/health/](http://127.0.0.1:8000/api/health/)
- ثبت‌نام: `POST /api/auth/register/`
- ورود: `POST /api/auth/login/`
- نشست فعلی: `GET /api/auth/session/`
- فهرست شهرها: `GET /api/cities/`
- فهرست دسته‌ها: `GET /api/categories/`
- فهرست و جستجوی آگهی: `GET /api/ads/`
- ثبت آگهی: `POST /api/ads/`
- جزئیات، ویرایش و حذف آگهی: `GET|PATCH|DELETE /api/ads/{id}/`
- فایل عکس آگهی: `GET /api/ads/{id}/images/{image_id}/`

## جستجو و فیلتر آگهی

`GET /api/ads/` برای مهمان هم باز است و به‌صورت پیش‌فرض فقط آگهی‌های منتشرشده و منقضی‌نشده را برمی‌گرداند.

پارامترها:

- `search`: جستجو در عنوان و توضیحات
- `category` و `city`: شناسه دسته یا شهر
- `min_price` و `max_price`: بازه قیمت؛ اگر هر کدام ارسال شود آگهی توافقی (`price` خالی) حذف می‌شود
- `lat` و `lon` و `radius_km`: جستجوی نزدیک؛ هر سه باید با هم بیایند
- `ordering`: `newest` (پیش‌فرض)، `price_asc` یا `price_desc`
- `page` و `page_size`: صفحه‌بندی بعد از فیلتر و مرتب‌سازی
- `status`: فقط مدیر می‌تواند آگهی‌های وضعیت دیگر را ببیند؛ مهمان یا کاربر عادی `403` می‌گیرد

نمونه‌ها:

```http
GET /api/ads/?search=bike&city=1&min_price=10
GET /api/ads/?search=bike&lat=35.70&lon=51.40&radius_km=5
```

در مرتب‌سازی `price_asc` و `price_desc` آگهی‌های توافقی در انتهای فهرست قرار می‌گیرند. آگهی ویژهٔ فعال قبل از آگهی‌های عادی می‌آید. شعاع جستجوی نزدیک حداقل ۱ کیلومتر است و مبدأ مانند مختصات آگهی به دو رقم اعشار گرد می‌شود.

## محدودیت تصاویر

- هر آگهی باید بین ۱ تا ۱۰ تصویر داشته باشد
- فرمت واقعی فایل باید `JPEG`، `PNG` یا `WebP` باشد
- حجم هر تصویر و مجموع تصاویر یک آگهی حداکثر ۲۰۰٬۰۰۰٬۰۰۰ بایت است
- ثبت و ویرایش تصویر با `multipart/form-data` انجام می‌شود
- اگر هر محدودیتی نقض شود کل درخواست `400` می‌شود و داده قبلی آگهی تغییر نمی‌کند

اجرای تست‌ها:

```powershell
python manage.py test accounts ads
```

این README در فاز ۱۳ کامل می‌شود: نمونه کد موقعیت مرورگر.
