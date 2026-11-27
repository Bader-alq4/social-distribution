import re
from urllib.parse import quote

from django import template
from django.utils.safestring import mark_safe
import markdown as md
import bleach

from social.models import Entry, HOST_PREFIX

register = template.Library()

# Only allow the tags/attributes a rendered entry should actually need.
ALLOWED_TAGS = [
    'p', 'br', 'strong', 'em', 'a', 'ul', 'ol', 'li',
    'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'blockquote',
    'code', 'pre', 'hr', 'img',
]
ALLOWED_ATTRIBUTES = {
    'a': ['href', 'title', 'rel'],
    'img': ['src', 'alt', 'title'],
}

# Finds the src of each <img> tag in bleach's output, in three groups:
#   group 1: '<img ... src="'   (the tag up to the opening quote, kept as is)
#   group 2: the URL            (the only part we may replace)
#   group 3: '"'                (the closing quote, kept as is)
# bleach writes attributes with double quotes
# a tag that doesn't match is simply left unchanged.
_IMG_SRC = re.compile(r'(<img\b[^>]*?\bsrc=")([^"]+)(")')

# An image entry's URL on any node: <entry id>/image
_IMAGE_ENTRY_URL = re.compile(r'^(https?://.+/api/authors/[^/]+/entries/[^/]+)/image/?$')


def _local_image_src(src):
    """Decide which URL an <img> should load from.

    Returns our own image route if src is another node's image entry that was pushed to us
    Otherwise returns the src unchanges
    """
    match = _IMAGE_ENTRY_URL.match(src)
    # Not an image entry link or one of our own images, which already goes through visibility check
    if match is None or src.startswith(HOST_PREFIX):
        return src

    # Another node's image that will only rewrite if that node is pushed to us
    image_id = match.group(1)
    if not Entry.objects.filter(id=image_id).exists():
        return src
    return '/api/entries/' + quote(image_id, safe='') + '/image'


@register.filter(name='render_markdown')
def render_markdown(value):
    """Convert Markdown source into sanitized HTML for display."""
    # markdown -> HTML 
    html = md.markdown(value, extensions=['extra'])
    
    # remove any tag/attribute not in the allow list
    clean_html = bleach.clean(html, tags=ALLOWED_TAGS, attributes=ALLOWED_ATTRIBUTES, strip=True)
    
    # point images pushed from other nodes at out stored copy
    clean_html = _IMG_SRC.sub(lambda m: m.group(1) + _local_image_src(m.group(2)) + m.group(3), clean_html)
    return mark_safe(clean_html)
