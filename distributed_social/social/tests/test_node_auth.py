"""HTTP Basic Auth for incoming requests from remote nodes."""
import base64

from cryptography.fernet import Fernet
from django.test import TestCase, override_settings
from django.urls import reverse

from social.models import Author, RemoteNode


def basic(username, password):
    return 'Basic ' + base64.b64encode(f'{username}:{password}'.encode()).decode()


@override_settings(NODE_CREDENTIAL_KEY=Fernet.generate_key().decode(),
                   PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class NodeAuthTests(TestCase):
    def test_node_basic_auth(self):
        node = RemoteNode(api_base_url='https://peer.example/', outbound_username='outgoing-user',
                          inbound_username='peer-node', inbound_enabled=True)
        node.set_outbound_password('outgoing-secret')
        node.set_inbound_password('incoming-secret')
        node.save()
        author = Author.objects.create_user(username='localuser', password='test-password',
                                            display_name='Local User', is_active=True)
        # a login-required endpoint
        url = reverse('follow_requests', args=[author.serial])

        def status(header=None):
            extra = {'HTTP_AUTHORIZATION': header} if header else {}
            return self.client.get(url, **extra).status_code

        # no credentials or a wrong password: rejected
        self.assertEqual(status(), 401)
        self.assertEqual(status(basic('peer-node', 'wrong')), 401)

        # valid node credentials: authenticated (the view may still refuse a non-owner)
        self.assertNotEqual(status(basic('peer-node', 'incoming-secret')), 401)

        # a local author's own login still works
        self.assertEqual(status(basic('localuser', 'test-password')), 200)

        # disabling the node cuts it off
        node.inbound_enabled = False
        node.save()
        self.assertEqual(status(basic('peer-node', 'incoming-secret')), 401)
