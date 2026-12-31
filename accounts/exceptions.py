from rest_framework.views import exception_handler


def api_exception_handler(exc, context):
    response = exception_handler(exc, context)
    if response is None:
        return None

    if response.status_code == 401:
        response.data = {
            'detail': response.data.get('detail', 'Authentication credentials were not provided or are invalid.')
        }
    elif response.status_code == 403:
        response.data = {
            'detail': response.data.get('detail', 'You do not have permission to perform this action.')
        }
    return response
