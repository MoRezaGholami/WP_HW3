from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed

from accounts.models import AuthToken


class AuthTokenAuthentication(BaseAuthentication):
    keyword = 'Bearer'

    def authenticate(self, request):
        header = get_authorization_header(request).decode('utf-8')
        if not header:
            return None

        parts = header.split()
        if len(parts) != 2 or parts[0] != self.keyword:
            raise AuthenticationFailed('Invalid authorization header.')

        token = (
            AuthToken.objects.select_related('user')
            .filter(key=parts[1])
            .first()
        )
        if token is None or not token.is_active:
            raise AuthenticationFailed('Invalid or revoked token.')
        if not token.user.is_active:
            raise AuthenticationFailed('User account is disabled.')
        return (token.user, token)

    def authenticate_header(self, request):
        return self.keyword
