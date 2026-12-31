from drf_spectacular.utils import OpenApiExample, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response


@extend_schema(
    tags=['system'],
    summary='Health check',
    description='Returns service status. Public endpoint used to verify that the API is running.',
    responses={
        200: {
            'type': 'object',
            'properties': {
                'status': {'type': 'string', 'example': 'ok'},
            },
        }
    },
    examples=[
        OpenApiExample(
            'Healthy service',
            value={'status': 'ok'},
            response_only=True,
        )
    ],
)
@api_view(['GET'])
@permission_classes([AllowAny])
def health(request):
    return Response({'status': 'ok'})
