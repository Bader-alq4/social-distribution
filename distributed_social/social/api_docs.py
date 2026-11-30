"""Explicit OpenAPI contract for the JSON API (including legacy routes).

Keep operation keys aligned with social.urls; test_api_docs enforces route/method
coverage. HTML page/form routes are intentionally outside this contract.
"""
import re

from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET

from .models import ContentType, VisibilityType


def ref(name):
    return {'$ref': f'#/components/schemas/{name}'}


def obj(properties, required=()):
    schema = {'type': 'object', 'properties': properties}
    if required:
        schema['required'] = list(required)
    return schema


def array(items):
    return {'type': 'array', 'items': items}


STRING = {'type': 'string'}
URL = {'type': 'string', 'format': 'uri'}
DATE = {'type': 'string', 'format': 'date-time'}
AUTH = [{'basicAuth': []}, {'sessionAuth': []}]
CONTENT_TYPE = {'type': 'string', 'enum': list(ContentType.values)}
VISIBILITY = ('Missing or inaccessible entries return 404. Direct reads allow public and '
              'unlisted entries, the owner, mutual friends for FRIENDS entries, and staff. '
              'Deleted entries are hidden from everyone.')
FEED = ('Newest first. Anonymous lists contain public entries; authenticated lists also '
        'contain own entries, followed authors’ unlisted entries, and mutual friends’ '
        'FRIENDS entries. Deleted entries are excluded.')


def schemas():
    author = obj({
        'id': URL, 'type': {'type': 'string', 'enum': ['author']},
        'host': URL, 'web': URL, 'displayName': STRING,
        'profileImage': STRING, 'github': STRING,
    }, ['id'])
    entry_write = obj({
        'title': {'type': 'string', 'example': 'Hello, federation!'}, 'description': STRING,
        'contentType': CONTENT_TYPE,
        'content': {'type': 'string', 'example': 'Hello from Goldenrod.', 'description': 'Nonempty text, Markdown, or valid base64 without a data URL prefix.'},
        'visibility': {'type': 'string', 'enum': ['PUBLIC', 'UNLISTED', 'FRIENDS']},
    }, ['title', 'contentType', 'content', 'visibility'])
    result = {
        'Author': author,
        'ProfileUpdate': obj({'displayName': STRING, 'profileImage': STRING, 'github': STRING}),
        'EntryWrite': entry_write,
        'Entry': obj({**entry_write['properties'], 'type': {'type': 'string', 'enum': ['entry']},
                      'id': URL, 'web': URL, 'author': ref('Author'), 'published': DATE,
                      'visibility': {'type': 'string', 'enum': list(VisibilityType.values)},
                      'comments': ref('Comments'), 'likes': ref('Likes'), 'updated': DATE,
                      'revoked': {'type': 'boolean', 'description': 'With DELETED, revoke this inbox only; a later entry can regrant access.'}}),
        'Like': obj({'type': {'type': 'string', 'enum': ['like']}, 'id': URL,
                     'author': ref('Author'), 'object': URL, 'published': DATE}),
        'Comment': obj({'type': {'type': 'string', 'enum': ['comment']}, 'id': URL,
                        'author': ref('Author'), 'entry': URL, 'contentType': CONTENT_TYPE,
                        'comment': STRING, 'published': DATE, 'web': URL, 'likes': ref('Likes')}),
        'CommentWrite': obj({'comment': {'type': 'string', 'minLength': 1},
                             'contentType': CONTENT_TYPE}, ['comment', 'contentType']),
        'Follow': obj({'type': {'type': 'string', 'enum': ['follow']}, 'summary': STRING,
                       'actor': ref('Author'), 'object': ref('Author')}, ['type', 'actor', 'object']),
        'Error': obj({'detail': STRING}),
        'ValidationError': {'type': 'object', 'description': 'Field names or non_field_errors mapped to validation messages.',
                            'additionalProperties': array(STRING)},
        'Entries': obj({'entries': array(ref('Entry'))}, ['entries']),
        'Authors': obj({'type': {'type': 'string', 'enum': ['authors']}, 'authors': array(ref('Author'))}),
        'ProfileForm': obj({name: STRING for name in ('display_name', 'description', 'profile_image', 'github')},
                           ['display_name', 'description', 'profile_image', 'github']),
    }
    for name, item, kind in [('Comments', 'Comment', 'comments'), ('Likes', 'Like', 'likes')]:
        result[name] = obj({'type': {'type': 'string', 'enum': [kind]}, 'id': URL, 'web': URL,
                            'page_number': {'type': 'integer'}, 'size': {'type': 'integer'},
                            'count': {'type': 'integer'}, 'src': array(ref(item))}, ['type', 'id'])
    result['RemoteEntry'] = obj({**result['Entry']['properties']}, ['type', 'id', 'author', 'visibility'])
    result['RemoteEntry']['description'] = (
        'Entry delivery/update: contentType is required unless visibility is DELETED. '
        'DELETED notices need only type, id, author.id and visibility. '
        'The entry ID must be under author.id/entries/ and author.id must belong to the authenticated node. '
        'Nested comments and likes are merged as origin-relayed previews. '
        'DELETED is permanent unless revoked is true, which revokes only this inbox. '
        'An optional updated timestamp prevents older entry versions replacing newer ones.')
    result['EntryWrite']['example'] = {
        'title': 'Hello, federation!', 'description': 'My first entry',
        'contentType': 'text/plain', 'content': 'Hello from Goldenrod.', 'visibility': 'PUBLIC',
    }
    result['ProfileUpdate']['example'] = {'displayName': 'Goldenrod author'}
    result['CommentWrite']['example'] = {'comment': 'Great post!', 'contentType': 'text/plain'}
    result['Follow']['example'] = {
        'type': 'follow', 'summary': 'Remote author wants to follow Local author',
        'actor': {'id': 'https://remote.example/api/authors/alice', 'displayName': 'Remote author'},
        'object': {'id': 'http://localhost:8000/api/authors/bob', 'displayName': 'Local author'},
    }
    result['RemoteEntry']['example'] = {
        **result['EntryWrite']['example'], 'type': 'entry',
        'id': 'https://remote.example/api/authors/alice/entries/hello',
        'author': {'id': 'https://remote.example/api/authors/alice', 'displayName': 'Remote author'},
    }
    return result


def response(description, schema=None, media='application/json'):
    value = {'description': description}
    if schema is not None:
        value['content'] = {media: {'schema': schema}}
    return value


def pagination(size=10, maximum=None):
    return [dict(name=name, **{'in': 'query'}, required=False,
                 description=description,
                 schema={'type': 'integer', 'minimum': 1, 'default': default,
                         **({'maximum': maximum} if name == 'size' and maximum else {})})
            for name, default, description in [
                ('page', 1, 'One-based page number.'), ('size', size, 'Items per page.')]]


def build_schema():
    paths = {}

    def add(path, method, summary, tag, output=None, *, description='', auth=False,
            body=None, codes=None, params=None, deprecated=False, media='application/json'):
        parameters = []
        for name in re.findall(r'{(.*?)}', path):
            fqid = name in ('foreign_fqid', 'entry_fqid', 'entry_id', 'comment_id')
            parameters.append({'name': name, 'in': 'path', 'required': True, 'schema': STRING,
                               'description': ('Full URL identifier (FQID), percent-encoded as a path value.' if fqid
                                               else 'Local identifier: the final segment of the resource URL.')})
        responses = codes or {'200': response('Success.', output)}
        responses = dict(responses)
        if '{' in path:
            responses.setdefault('404', response('Resource missing, inaccessible, or relationship absent.', ref('Error')))
        if auth:
            responses.setdefault('401', response('Authentication required or invalid Basic credentials.', ref('Error')))
            responses.setdefault('403', response('Permission denied or session CSRF validation failed.', ref('Error')))
        operation = {'operationId': summary.replace(' ', '_').replace('/', '_').lower(),
                     'summary': summary, 'description': description or summary + '.', 'tags': [tag],
                     'security': AUTH if auth else [{}, *AUTH],
                     'parameters': parameters + (params or []), 'responses': responses}
        if body:
            operation['requestBody'] = {'required': True, 'content': {media: {'schema': body}}}
            responses.setdefault('400', response('Invalid input.', {'anyOf': [ref('Error'), ref('ValidationError')]}))
        if deprecated:
            operation['deprecated'] = True
        paths.setdefault(path, {})[method] = operation

    base = '/api/authors/{author_serial}/entries/'
    detail = base + '{entry_serial}'
    add('/api/authors/', 'get', 'List active local authors', 'Authors', ref('Authors'), params=pagination(),
        description='Approved local authors ordered by registration date and ID. A page beyond the end is empty. Invalid page/size values fall back to defaults or are clamped to one; size has no upper cap.')
    author = '/api/authors/{id}/'
    add(author, 'get', 'Get author profile', 'Authors', ref('Author'))
    add(author, 'put', 'Update own profile', 'Authors', ref('Author'), auth=True, body=ref('ProfileUpdate'),
        description='Only the matching local author may update. PUT is partial: omitted fields are retained; id is ignored. This endpoint does not update description.')
    add(author + 'edit/', 'post', 'Submit profile form', 'Authors', auth=True, body=ref('ProfileForm'),
        media='application/x-www-form-urlencoded',
        codes={'302': {'description': 'Redirect to the author HTML profile.', 'headers': {'Location': {'schema': STRING}}}},
        description='Session authentication only; requires the profile owner and a CSRF token. Uses snake_case form fields and returns an HTML redirect.')
    paths[author + 'edit/']['post']['security'] = [{'sessionAuth': []}]
    add('/api/entries/', 'get', 'Browse public entries', 'Entries', ref('Entries'), params=pagination(maximum=100),
        description='Node-wide public entries, newest first. Size defaults to 10 for invalid/nonpositive input and is capped at 100. Invalid page selects page one; a page beyond the end selects the last page.')
    add('/api/stream/', 'get', 'Read visible stream', 'Entries', ref('Entries'), params=pagination(maximum=100),
        description=FEED + ' Pagination follows the public browse endpoint. Staff receive the ordinary stream visibility rules.')
    add(base, 'get', 'List author entries', 'Entries', ref('Entries'), params=pagination(),
        description=FEED + ' Staff can list all non-deleted entries. Size must be a positive integer and is not capped; out-of-range pages select the last page.')
    for method, summary, code in [('post', 'Create own entry', '201'), ('put', 'Replace own entry', '200')]:
        add(base if method == 'post' else detail, method, summary, 'Entries', auth=True,
            body=ref('EntryWrite'), codes={code: response('Saved entry.', ref('Entry'))},
            description='Local author owner only. Required write fields must all be supplied. Image content must be valid base64. Saves and delivers updates to remote recipients. Use DELETE to remove an entry.')
    add(detail, 'get', 'Get local entry', 'Entries', ref('Entry'), description=VISIBILITY)
    add(detail, 'delete', 'Delete own entry', 'Entries', auth=True,
        codes={'204': response('Soft-deleted; empty response.')},
        description='Owner only. Marks visibility DELETED and notifies previous remote recipients. Repeated deletion returns 404.')
    add('/api/entries/{entry_fqid}', 'get', 'Get entry by FQID', 'Entries', ref('Entry'), description=VISIBILITY)
    for path, summary in [(detail + '/image', 'Get local entry image'), ('/api/entries/{entry_fqid}/image', 'Get image by FQID')]:
        add(path, 'get', summary, 'Images', description=VISIBILITY + ' Non-image entries return 404. Only PNG and JPEG are served.',
            codes={'200': {'description': 'Decoded image bytes.', 'content': {
                mime: {'schema': {'type': 'string', 'format': 'binary'}} for mime in ('image/png', 'image/jpeg')}}})
    for path, name, summary, size in [
        (detail + '/comments', 'Comments', 'List entry comments', 5),
        (detail + '/likes', 'Likes', 'List entry likes', 50),
        ('/api/authors/{author_serial}/commented/{comment_serial}/likes', 'Likes', 'List comment likes', 50),
    ]:
        add(path, 'get', summary, 'Interactions', ref(name), params=pagination(size, 100),
            description=VISIBILITY + ' Newest first. page and size must be positive integers (400 otherwise); size is capped at 100. Pages past the end have empty src.',
            codes={'200': response('Collection envelope.', ref(name)), '400': response('Invalid pagination.', ref('Error'))})
    add('/api/authors/{id}/entries/{entry_serial}/likes/', 'get', 'List legacy entry likes', 'Legacy', ref('Likes'),
        auth=True, deprecated=True, description='Authenticated access to visible entry likes. Fixed first page of up to 50 items; no query pagination. The envelope omits web. Prefer the author-scoped /likes route without a trailing slash.')
    add('/api/entries/{entry_id}/comments/', 'get', 'List legacy entry comments', 'Legacy', array(ref('Comment')),
        auth=True, deprecated=True, description='Authenticated read of comments for a visible entry FQID. Returns a bare array, newest first, without pagination. Prefer the author-scoped collection route.')
    add('/api/entries/{entry_id}/comments/create/', 'post', 'Create entry comment', 'Interactions', auth=True,
        body=ref('CommentWrite'), codes={'201': response('Created comment.', ref('Comment'))},
        description='Requires a visible parent entry. comment must be nonempty text. Hidden/missing entry or blank-only text returns 404; missing fields or unknown contentType returns 400.')
    add('/api/comments/{comment_id}/likes/', 'post', 'Like comment', 'Interactions', auth=True,
        codes={'200': response('Existing like (idempotent).', ref('Like')), '201': response('Created like.', ref('Like')),
               '400': response('Parent entry missing or inaccessible.', ref('Error'))},
        description='No request body. Like a comment by its full URL ID; repeated requests return the existing like. Requires access to its parent entry.')
    root = '/api/authors/{serial}/'
    for kind in ('following', 'followers'):
        envelope = obj({'type': {'type': 'string', 'enum': [kind]}, kind: array(ref('Author'))})
        add(root + kind + '/', 'get', 'List ' + kind, 'Follows', envelope, auth=True,
            description='Owner only. All accepted relationships, without pagination. Unknown remote profiles may contain only id.')
        path = root + kind + '/{foreign_fqid}/'
        add(path, 'get', 'Check ' + kind + ' relationship', 'Follows', ref('Author'), auth=True,
            description=('Owner only.' if kind == 'following' else 'Any authenticated caller, including a node, may check.') + ' Returns the related author if accepted, otherwise 404.')
        add(path, 'put', 'Request follow' if kind == 'following' else 'Approve follower', 'Follows', auth=True,
            codes=({'200': response('Existing request.', ref('Follow')), '201': response('New request.', ref('Follow')),
                    '400': response('Invalid follow (for example, self-follow).', ref('Error')),
                    '502': response('Remote inbox delivery failed; new relationship rolled back.', ref('Error'))}
                   if kind == 'following' else {'200': response('Approved follower.', ref('Author'))}),
            description=('Owner only; no body. Local follows remain pending approval. Remote author profiles are fetched and requests are sent to their inbox; remote follows are accepted locally.'
                         if kind == 'following' else 'Owner only; no body. Approves an existing pending request; absent request returns 404.'))
        add(path, 'delete', 'Unfollow author' if kind == 'following' else 'Remove follower', 'Follows', auth=True,
            codes={'204': response('Relationship removed; empty response.')},
            description='Owner or the enabled peer hosting foreign_fqid; no body. Owner requests notify remote peers, retaining failed notifications for sync_federation retries. Peer requests are idempotent and limited to their own authors. Missing local-owner relationships return 404.')
    add(root + 'follow_requests/', 'get', 'List pending follow requests', 'Follows', auth=True,
        output=obj({'type': {'type': 'string', 'enum': ['follow_requests']}, 'follow_requests': array(ref('Follow'))}),
        description='Owner only. Pending incoming follow activities, without pagination.')
    add(root + 'inbox', 'post', 'Receive federated activity', 'Federation', auth=True,
        body={'oneOf': [ref('RemoteEntry'), ref('Follow'), ref('Comment'), ref('Like')]}, codes={'200': response('Activity accepted; empty response.')},
        description='Registered enabled remote nodes only, using inbound HTTP Basic credentials. Local user credentials or sessions return 403. Accepts entries, follow requests, comments, and likes. Comments and likes must target an accessible entry (or its comment) owned by this inbox author, or an entry copy actively granted to this inbox author. Friends-only copy recipients accept interactions only from a friend of the entry owner. Sender IDs must belong to the authenticated node; repeated activities are idempotent.')
    paths[root + 'inbox']['post']['security'] = [{'basicAuth': []}]
    return {
        'openapi': '3.0.3',
        'info': {'title': 'Goldenrod Distributed Social API', 'version': '1.0.0',
                 'description': 'Local author, entry and interaction APIs plus node federation. '
                 'Paths preserve significant trailing slashes. Serial identifiers are final URL segments; FQIDs are full URL IDs. '
                 'Use HTTP Basic for a local account or configured node credentials, or log in at /login/ for a browser session. '
                 'Session writes require CSRF; Swagger UI supplies the token automatically. Node credentials do not grant local author ownership. '
                 'Entry responses include bounded comments (5) and likes (50) previews; follow their collection URLs for more.'},
        'servers': [{'url': '/'}], 'paths': paths,
        'tags': [{'name': name} for name in ('Authors', 'Entries', 'Images', 'Interactions', 'Follows', 'Federation', 'Legacy')],
        'components': {'schemas': schemas(), 'securitySchemes': {
            'basicAuth': {'type': 'http', 'scheme': 'basic', 'description': 'Local username/password or registered node inbound credentials.'},
            'sessionAuth': {'type': 'apiKey', 'in': 'cookie', 'name': 'sessionid',
                            'description': 'Log in through /login/. Browser supplies this cookie; do not enter it manually. Unsafe requests also require X-CSRFToken.'},
        }},
    }


@require_GET
def openapi_schema(request):
    return JsonResponse(build_schema())


@require_GET
@ensure_csrf_cookie
def swagger_ui(request):
    return render(request, 'api_docs.html')
