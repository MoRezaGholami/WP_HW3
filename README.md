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

## مستندات API

- Swagger: [http://127.0.0.1:8000/api/docs/](http://127.0.0.1:8000/api/docs/)
- OpenAPI schema: [http://127.0.0.1:8000/api/schema/](http://127.0.0.1:8000/api/schema/)
- Health check: [http://127.0.0.1:8000/api/health/](http://127.0.0.1:8000/api/health/)

اجرای تست‌های فعلی:

```powershell
python manage.py test accounts ads
```

این README در فاز ۱۳ کامل می‌شود: ساخت مدیر، ورود و توکن، محدودیت تصاویر، و نمونه کد موقعیت مرورگر.
