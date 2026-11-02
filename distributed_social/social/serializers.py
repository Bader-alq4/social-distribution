"""
Copyright (c) 2026 All Rights Reserved.
Authors: Aidan Undheim,
"""

from rest_framework import serializers

from .models import MAX_URL_LEN, HOST_PREFIX, API_PREFIX, Author, Comment, Entry, Following, Like, ContentType, VisibilityType


class AuthorSerializer(serializers.ModelSerializer):
    # Permit an explicit FQID when importing an author; otherwise use its default.
    id = serializers.URLField(max_length=MAX_URL_LEN, required=False)
    # convert snake_case to camelCase, and other styistic conversions
    profileImage = serializers.URLField(source="profile_image")
    displayName = serializers.CharField(source="display_name")
    

    class Meta:
        model = Author
        fields = (
            "id", "displayName", "profileImage", "github",
        )

    def create(self, validated_data):
        # Public profile imports must not receive a usable password.
        return Author.objects.create_user(password=None, **validated_data)

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data.update({
            "type": "author",
            "host": HOST_PREFIX + API_PREFIX,
            "web": data["id"].replace(API_PREFIX, '')
        })
        return data

class NestedAuthorField(serializers.Field):
    """Translate between an author FQID and a nested public profile."""

    def to_internal_value(self, data):
        if not isinstance(data, dict) or "id" not in data:
            raise serializers.ValidationError("Expected an author object with an 'id' URL.")
        return serializers.URLField(max_length=MAX_URL_LEN).run_validation(data["id"])

    def to_representation(self, value):
        profiles = self.context.get("authors", {})
        if value in profiles:
            profile = profiles[value]
            if isinstance(profile, Author):
                return AuthorSerializer(profile, context=self.context).data
            # Context profiles may be API dictionaries or model-style dictionaries.
            # Run both through AuthorSerializer so aliases stay in one place.
            instance = {"id": value}
            for name, field in AuthorSerializer(context=self.context).fields.items():
                source = field.source or name
                if name == "id":
                    continue
                if name in profile:
                    instance[source] = profile[name]
                elif source in profile:
                    instance[source] = profile[source]
                else:
                    instance[source] = None
            data = dict(AuthorSerializer(instance, context=self.context).data)
            # AuthorSerializer's host is local; remote profiles must retain theirs.
            data["host"] = profile.get("host", value.split("/authors/", 1)[0] + "/")
            data["web"] = profile.get("web", data["web"])
            return data
        author = Author.objects.filter(pk=value).first()
        if author is not None:
            return AuthorSerializer(author, context=self.context).data
        return {"id": value}


# TODO: serialize comments and likes as well after I figure out paging
class EntrySerializer(serializers.ModelSerializer):
    author = NestedAuthorField()
    id = serializers.URLField(max_length=MAX_URL_LEN, required=False)

    class Meta:
        model = Entry
        fields = (
            "id", "author", "contentType", "content", "title", "description",
            "published", "visibility",
        )

    def validate_id(self, value):
        if self.instance is not None and value != self.instance.pk:
            raise serializers.ValidationError("An existing object's ID cannot be changed.")
        return value


class EntryWriteSerializer(serializers.ModelSerializer):
    """
    Validates the data submitted when creating or editing an entry,
    including content and visibility.

    """

    class Meta:
        model = Entry
        fields = (
            "title",
            "description",
            "contentType",
            "content",
            "visibility",
        )
        # specify which fields are required for creating an entry
        extra_kwargs = {
            "title": {"required": True},
            "contentType": {"required": True},
            "content": {"required": True},
            "visibility": {"required": True},
        }

    def validate_visibility(self, value):
        """Deleted entries must be deleted through DELETE, not POST or PUT."""
        if value == VisibilityType.DELETED:
            raise serializers.ValidationError(
                "Use the DELETE endpoint to delete an entry."
            )

        return value

    def validate_content(self, value):
        """Reject empty entry content."""
        if not value.strip():
            raise serializers.ValidationError(
                "Entry content cannot be empty."
            )

        return value

    def validate(self, attrs):
        """Check that image entries contain valid base64 data."""
        import base64
        # provides an error type that helps us catch decoding problems
        import binascii

        # get the content type
        content_type = attrs.get(
            "contentType",
            getattr(self.instance, "contentType", None)
        )

        # get the content
        content = attrs.get(
            "content",
            getattr(self.instance, "content", "")
        )

        # check if content type is an image
        if content_type in (
            ContentType.BASE64,
            ContentType.PNG,
            ContentType.JPEG,
        ):
            # validate base64
            try:
                # attempt to decode the submitted string
                base64.b64decode(content, validate=True)
            except (binascii.Error, ValueError):
                raise serializers.ValidationError({
                    "content": "Image content must contain valid base64 data."
                })

        # return the validated data
        return attrs


class CommentSerializer(EntrySerializer):
    class Meta:
        model = Comment
        fields = ("id", "author", "entry", "contentType", "comment", "published")


class LikeSerializer(EntrySerializer):
    class Meta:
        model = Like
        fields = ("id", "author", "object", "published")


class FollowingSerializer(serializers.ModelSerializer):
    actor = NestedAuthorField(source="follower")
    object = NestedAuthorField(source="following")

    class Meta:
        model = Following
        fields = ("actor", "object")

    def validate(self, attrs):
        if self.instance is not None:
            for name in ("follower", "following"):
                if name in attrs and attrs[name] != getattr(self.instance, name):
                    raise serializers.ValidationError({name: "A follow endpoint cannot be changed."})
        return attrs


    def to_representation(self, instance):
        # TODO: the spec mentions a follow "state" (requesting, accepted, or rejected) but the example doesn't have that
        # Add a "state" key here if other groups' nodes turn out to send one or expect one
        data = super().to_representation(instance) # runs normal serializer
        actor_name = data["actor"].get("displayName", data["actor"]["id"])
        target_name = data["object"].get("displayName", data["object"]["id"])
        return {
            "type": "follow",
            "summary": f"{actor_name} wants to follow {target_name}",
            **data,
        }

# Present an entry to any reader for API responses and browser templates
class EntryReadSerializer(serializers.ModelSerializer):
    type = serializers.SerializerMethodField()
    web = serializers.SerializerMethodField()
    author = NestedAuthorField()

    def get_type(self, obj):
        return "entry"

    def get_web(self, obj):
        # strip the "api/" segment out of the FQID to get the browser-facing URL,
        return obj.pk.replace(API_PREFIX, '')

    class Meta:
        model = Entry
        fields = [
            "type", "id", "web", "title", "description", 
            "contentType", "content", "author", "published", "visibility"
        ]

        read_only_fields = fields
