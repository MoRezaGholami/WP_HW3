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

اجرای تست‌ها:

```powershell
python manage.py test accounts ads
```

این README در فاز ۱۳ کامل می‌شود: محدودیت تصاویر و نمونه کد موقعیت مرورگر.
