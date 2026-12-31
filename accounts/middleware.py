from accounts.apilimit import enforce_api_limit


class ApiRateLimitMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        blocked = enforce_api_limit(request)
        if blocked is not None:
            return blocked
        return self.get_response(request)
