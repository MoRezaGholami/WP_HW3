def add_rate_limit_responses(result, generator, request, public):
    retry_after = {
        'description': 'Seconds to wait before retrying.',
        'schema': {'type': 'integer'},
    }
    too_many = {
        'description': 'Too many requests. The Retry-After header is the wait in seconds.',
        'headers': {'Retry-After': retry_after},
        'content': {
            'application/json': {
                'schema': {
                    'type': 'object',
                    'properties': {'detail': {'type': 'string'}},
                },
                'example': {'detail': 'Too many requests.'},
            }
        },
    }
    for path_item in result.get('paths', {}).values():
        for method, operation in path_item.items():
            if method.startswith('x-') or not isinstance(operation, dict):
                continue
            operation.setdefault('responses', {}).setdefault('429', too_many)
    return result
