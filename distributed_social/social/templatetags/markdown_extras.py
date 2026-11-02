from django import template
from django.utils.safestring import mark_safe
import markdown as md
import bleach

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

@register.filter(name='render_markdown')
def render_markdown(value):
    """Convert Markdown source into sanitized HTML for display."""
    html = md.markdown(value, extensions=['extra'])
    clean_html = bleach.clean(html, tags=ALLOWED_TAGS, attributes=ALLOWED_ATTRIBUTES, strip=True)
    return mark_safe(clean_html)
