import unittest
from typing import Any

from app.main import app


def _schema_has_example(
    schema: dict[str, Any],
    schemas: dict[str, Any],
) -> bool:
    if "example" in schema or "examples" in schema:
        return True
    reference = schema.get("$ref")
    if isinstance(reference, str) and reference.startswith("#/components/schemas/"):
        return _schema_has_example(
            schemas[reference.rsplit("/", maxsplit=1)[-1]],
            schemas,
        )
    properties = schema.get("properties", {})
    if any(_schema_has_example(value, schemas) for value in properties.values()):
        return True
    items = schema.get("items")
    return isinstance(items, dict) and _schema_has_example(items, schemas)


class OpenAPIDocumentationTests(unittest.TestCase):
    def test_every_endpoint_documents_examples_and_statuses(self) -> None:
        specification = app.openapi()
        schemas = specification["components"]["schemas"]
        operation_count = 0

        for path, path_item in specification["paths"].items():
            for method, operation in path_item.items():
                if method not in {"get", "post", "put", "patch", "delete"}:
                    continue
                operation_count += 1
                self.assertTrue(operation.get("summary"), f"{method} {path}")
                description = operation.get("description", "")
                for section in (
                    "Description:",
                    "Request Example:",
                    "Response Example:",
                    "Validation Errors:",
                    "Authorization Requirements:",
                    "Swagger Examples:",
                    "Error Responses:",
                    "HTTP Status Codes:",
                ):
                    self.assertIn(section, description, f"{method} {path}")

                if (
                    "No authentication required" in description
                    or "No bearer access token is required" in description
                ):
                    self.assertNotIn("security", operation, f"{method} {path}")
                else:
                    self.assertTrue(operation.get("security"), f"{method} {path}")

                for parameter in operation.get("parameters", []):
                    if parameter.get("in") in {"path", "query"}:
                        parameter_schema = parameter.get("schema", {})
                        self.assertTrue(
                            "example" in parameter
                            or "examples" in parameter
                            or "example" in parameter_schema
                            or "examples" in parameter_schema,
                            f"{method} {path} parameter {parameter['name']} "
                            "is missing a Swagger example",
                        )

                request_body = operation.get("requestBody")
                if request_body is not None:
                    contents = request_body.get("content", {}).values()
                    self.assertTrue(
                        any("examples" in content for content in contents),
                        f"{method} {path} is missing a Swagger request example",
                    )

                self.assertTrue(operation.get("responses"), f"{method} {path}")
                for status_code, response in operation["responses"].items():
                    contents = response.get("content", {}).values()
                    if status_code.startswith(("4", "5")):
                        self.assertTrue(
                            any("examples" in content for content in contents),
                            f"{method} {path} {status_code} is missing a Swagger error example",
                        )
                    if not status_code.startswith("2"):
                        continue
                    if status_code == "204":
                        self.assertNotIn("content", response)
                        continue
                    contents = response.get("content", {}).values()
                    self.assertTrue(
                        any(
                            "examples" in content
                            or _schema_has_example(content.get("schema", {}), schemas)
                            for content in contents
                        ),
                        f"{method} {path} {status_code} is missing a Swagger response example",
                    )

        self.assertEqual(operation_count, 22)


if __name__ == "__main__":
    unittest.main()
