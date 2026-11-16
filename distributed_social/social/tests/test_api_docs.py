"""Guard the explicit contract against undocumented routes and broken references."""
import re

from django.test import SimpleTestCase
from django.urls import reverse

from social.api_docs import build_schema
from social.urls import urlpatterns


class ApiDocumentationTests(SimpleTestCase):
    def test_public_documentation(self):
        response = self.client.get(reverse('swagger_ui'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'SwaggerUIBundle')
        self.assertContains(response, reverse('openapi_schema'))
        self.assertIn('csrftoken', response.cookies)
        response = self.client.get(reverse('openapi_schema'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['openapi'], '3.0.3')
        self.assertEqual(self.client.post(reverse('openapi_schema')).status_code, 405)

    def test_every_api_route_and_method_is_documented(self):
        schema = build_schema()
        expected_paths = set()
        for route in urlpatterns:
            path = '/' + str(route.pattern)
            if not path.startswith('/api/'):
                continue
            path = re.sub(r'<(?:\w+:)?(\w+)>', r'{\1}', path)
            expected_paths.add(path)
            self.assertIn(path, schema['paths'])
            methods = {method.lower() for method in route.callback.cls.http_method_names}
            methods -= {'options', 'head'}
            self.assertEqual(methods, set(schema['paths'][path]), path)
        self.assertEqual(expected_paths, set(schema['paths']))

    def test_references_parameters_and_operation_ids(self):
        schema = build_schema()
        operation_ids = set()
        for path, operations in schema['paths'].items():
            for operation in operations.values():
                self.assertNotIn(operation['operationId'], operation_ids)
                operation_ids.add(operation['operationId'])
                self.assertTrue(operation['description'])
                self.assertTrue(operation['responses'])
                self.assertEqual(set(re.findall(r'{(.*?)}', path)), {
                    parameter['name'] for parameter in operation['parameters'] if parameter['in'] == 'path'
                })

        def check(value):
            if isinstance(value, dict):
                if '$ref' in value:
                    target = schema
                    for part in value['$ref'].removeprefix('#/').split('/'):
                        self.assertIn(part, target)
                        target = target[part]
                for child in value.values():
                    check(child)
            elif isinstance(value, list):
                for child in value:
                    check(child)
        check(schema)
