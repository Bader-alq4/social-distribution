"""
Copyright (c) 2026 All Rights Reserved.
Authors: Aidan Undheim,
"""

from rest_framework import serializers

from .models import MAX_URL_LEN, HOST_PREFIX, API_PREFIX, Author, Comment, Entry, Following, Like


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


class CommentSerializer(EntrySerializer):
    class Meta:
        model = Comment
        fields = ("id", "author", "entry", "contentType", "comment", "published")


class LikeSerializer(EntrySerializer):
    class Meta:
        model = Like
        fields = ("id", "author", "object", "published")


class FollowingSerializer(serializers.ModelSerializer):
    follower = NestedAuthorField()
    following = NestedAuthorField()

    class Meta:
        model = Following
        fields = ("follower", "following", "accepted")

    def validate(self, attrs):
        if self.instance is not None:
            for name in ("follower", "following"):
                if name in attrs and attrs[name] != getattr(self.instance, name):
                    raise serializers.ValidationError({name: "A follow endpoint cannot be changed."})
        return attrs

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
            


    
    