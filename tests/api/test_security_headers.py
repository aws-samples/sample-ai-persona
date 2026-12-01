"""API tests for the image-source Content-Security-Policy.

Images load as soon as a page opens, so an injected ``<img>`` pointing at
another host would leak whatever is in its URL without a click. The policy
keeps images on this origin, inline data/blob previews and the app's own
bucket (avatars and attachments are presigned S3 redirects).
"""

from fastapi.testclient import TestClient
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import PlainTextResponse
from starlette.routing import Route

from web.security_headers import ImageSourcePolicyMiddleware, image_source_policy


def _directives(policy: str) -> dict[str, list[str]]:
    result = {}
    for part in policy.split(";"):
        tokens = part.split()
        if tokens:
            result[tokens[0]] = tokens[1:]
    return result


class TestImageSourcePolicy:
    def test_allows_only_this_origin_and_inline_previews_without_a_bucket(self):
        sources = _directives(image_source_policy(None, "ap-northeast-1"))["img-src"]
        assert sorted(sources) == sorted(["'self'", "data:", "blob:"])

    def test_adds_exactly_the_app_bucket(self):
        policy = image_source_policy("my-bucket", "ap-northeast-1")
        sources = _directives(policy)["img-src"]
        assert "https://my-bucket.s3.ap-northeast-1.amazonaws.com" in sources
        assert not any("*" in s or s in ("https:", "http:") for s in sources)

    def test_restricts_images_only(self):
        # A script or style directive would break htmx / Alpine pages.
        policy = image_source_policy("my-bucket", "ap-northeast-1")
        assert set(_directives(policy)) == {"img-src"}


def _app(policy: str) -> ImageSourcePolicyMiddleware:
    async def page(request: Request) -> PlainTextResponse:
        return PlainTextResponse("ok")

    async def own_policy(request: Request) -> PlainTextResponse:
        return PlainTextResponse(
            "ok", headers={"Content-Security-Policy": "default-src 'none'"}
        )

    app = Starlette(routes=[Route("/page", page), Route("/own", own_policy)])
    return ImageSourcePolicyMiddleware(app, policy=policy)


class TestImageSourcePolicyMiddleware:
    def test_every_response_carries_the_policy(self):
        client = TestClient(_app("img-src 'self'"))
        response = client.get("/page")
        assert response.headers["content-security-policy"] == "img-src 'self'"

    def test_a_route_policy_is_not_overwritten(self):
        client = TestClient(_app("img-src 'self'"))
        response = client.get("/own")
        assert response.headers.get_list("content-security-policy") == [
            "default-src 'none'"
        ]

    def test_the_real_app_sends_the_policy(self):
        from web.main import app

        response = TestClient(app).get("/health")
        assert "img-src" in response.headers["content-security-policy"]
