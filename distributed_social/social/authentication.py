

from .models import RemoteNode
from rest_framework.authentication import BasicAuthentication

class NodeUser:
    """request.user when the caller is another node, not a local user. """

    is_authenticated = True
    is_node = True
    is_staff = False
    is_superuser = False
    id=None
    pk=None

    def __init__(self, node):
        self.node = node

class NodeBasicAuthentication(BasicAuthentication):
    """Authenticate requests from other nodes using HTTP Basic Auth."""

    def authenticate_credentials(self, userid, password, request=None):
        node = RemoteNode.objects.filter(inbound_username=userid, inbound_enabled=True).first()
        if node and node.check_inbound_password(password):
            return (NodeUser(node), node)
        return super().authenticate_credentials(userid, password, request)
            