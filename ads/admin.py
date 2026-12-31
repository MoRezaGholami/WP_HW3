from django.contrib import admin

from ads.models import Ad, AdImage, Category, City, Favorite, Report


@admin.register(City)
class CityAdmin(admin.ModelAdmin):
    search_fields = ('name',)


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ('name', 'parent')
    search_fields = ('name',)


class AdImageInline(admin.TabularInline):
    model = AdImage
    extra = 0


@admin.register(Ad)
class AdAdmin(admin.ModelAdmin):
    list_display = ('id', 'title', 'owner', 'status', 'city', 'created_at')
    list_filter = ('status', 'city', 'category')
    search_fields = ('title', 'description')
    inlines = [AdImageInline]


@admin.register(Report)
class ReportAdmin(admin.ModelAdmin):
    list_display = ('id', 'ad', 'reporter', 'status', 'created_at')
    list_filter = ('status',)


@admin.register(Favorite)
class FavoriteAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'ad', 'created_at')
