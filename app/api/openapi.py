from typing import Any


def error_response(description: str, example_detail: str) -> dict[str, Any]:
    return {
        "description": description,
        "content": {
            "application/json": {
                "examples": {
                    "error": {
                        "summary": description,
                        "value": {"detail": example_detail},
                    }
                }
            }
        },
    }


def json_response_example(
    description: str,
    summary: str,
    example: dict[str, Any],
) -> dict[str, Any]:
    return {
        "description": description,
        "content": {
            "application/json": {
                "examples": {
                    "success": {
                        "summary": summary,
                        "value": example,
                    }
                }
            }
        },
    }


def binary_response_example(
    description: str,
    media_type: str,
    summary: str,
    example: str,
) -> dict[str, Any]:
    return {
        "description": description,
        "content": {
            media_type: {
                "schema": {"type": "string", "format": "binary"},
                "examples": {
                    "success": {
                        "summary": summary,
                        "value": example,
                    }
                },
            }
        },
    }


def request_body_example(
    media_type: str,
    summary: str,
    example: dict[str, Any],
) -> dict[str, Any]:
    return {
        "requestBody": {
            "content": {
                media_type: {
                    "examples": {
                        "request": {
                            "summary": summary,
                            "value": example,
                        }
                    }
                }
            }
        }
    }


def endpoint_description(
    purpose: str,
    request_example: str,
    response_example: str,
    error_responses: list[str],
    status_codes: list[str],
    *,
    authorization_requirements: str = (
        "Requires a valid bearer access token and an active Doctor account. "
        "Access is limited to resources owned by the authenticated doctor."
    ),
) -> str:
    errors = "; ".join(error_responses) if error_responses else "None"
    statuses = "; ".join(status_codes)
    validation_errors = next(
        (
            error
            for error in error_responses
            if error.startswith("422 ")
        ),
        "None documented for this endpoint.",
    )
    return (
        f"**Description:** {purpose}\n\n"
        f"**Request Example:** {request_example}\n\n"
        f"**Response Example:** {response_example}\n\n"
        f"**Validation Errors:** {validation_errors}\n\n"
        f"**Authorization Requirements:** {authorization_requirements}\n\n"
        "**Swagger Examples:** Request and response examples are included in the "
        "OpenAPI definition where applicable; see the examples in Swagger UI.\n\n"
        f"**Error Responses:** {errors}\n\n"
        f"**HTTP Status Codes:** {statuses}"
    )
