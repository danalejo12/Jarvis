from rest_framework.views import exception_handler as drf_exception_handler


def exception_handler(exc, context):
    response = drf_exception_handler(exc, context)
    if response is not None and "detail" not in response.data:
        def flatten(value):
            if isinstance(value, dict):
                return "; ".join(f"{key}: {flatten(item)}" for key, item in value.items())
            if isinstance(value, list):
                return "; ".join(flatten(item) for item in value)
            return str(value)
        response.data = {"detail": flatten(response.data)}
    return response
