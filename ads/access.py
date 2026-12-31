from django.http import Http404
from rest_framework.exceptions import PermissionDenied

from ads.services import can_view_ad


def reject_resource_id_swap(request, ad):
    for field in ('id', 'ad_id'):
        if field not in request.data:
            continue
        try:
            requested_id = int(request.data.get(field))
        except (TypeError, ValueError) as exc:
            raise PermissionDenied('Ad id cannot be changed.') from exc
        if requested_id != ad.id:
            raise PermissionDenied('Ad id cannot be changed.')

    if 'owner_id' in request.data:
        try:
            requested_owner = int(request.data.get('owner_id'))
        except (TypeError, ValueError) as exc:
            raise PermissionDenied('Ad owner cannot be changed.') from exc
        if requested_owner != ad.owner_id:
            raise PermissionDenied('Ad owner cannot be changed.')


def require_ad_owner(request, ad, message='Only the ad owner can change this ad.'):
    if ad.owner_id == request.user.id:
        return
    if can_view_ad(request.user, ad):
        raise PermissionDenied(message)
    raise Http404


def require_owner_or_admin(request, ad, message='Only the owner or an admin can delete this ad.'):
    is_owner = ad.owner_id == request.user.id
    is_admin = getattr(request.user, 'is_admin', False)
    if is_owner or is_admin:
        return
    if can_view_ad(request.user, ad):
        raise PermissionDenied(message)
    raise Http404
