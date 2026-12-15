"""Recipe pictures: openly licensed photos picked from Openverse (faked here), or uploaded photos;
served from signed addresses."""
import asyncio
import io
import time

import httpx
import pytest
from PIL import Image

from app.services.images import (BadPhoto, ImageStore, PhotoSearchError, credit_of, fetch_photo, search_photos,
                                 search_photos_for, search_queries, search_query, to_webp)
from tests import test_app
from tests.test_app import ALICE, BOB, add, make_client

CAROL = {"Authorization": "Bearer carol-token"}   # an admin


def png(width=1600, height=1200, colour=(200, 80, 40)):
    out = io.BytesIO()
    Image.new("RGB", (width, height), colour).save(out, "PNG")
    return out.getvalue()


OPENVERSE_ITEM = {"id": "0c52d88c-fbcb-436e", "title": "Tomato rice", "url": "https://photos.example/tomato.jpg",
                  "thumbnail": "https://api.openverse.org/v1/images/0c52d88c-fbcb-436e/thumb/", "creator": "avlxyz",
                  "license": "by-sa", "license_version": "2.0", "width": 1024, "height": 768,
                  "license_url": "https://creativecommons.org/licenses/by-sa/2.0/",
                  "foreign_landing_url": "https://www.flickr.com/photos/x/1222357676"}


def fake_openverse(photo=None):
    def handler(request):
        if request.url.host == "photos.example":
            return httpx.Response(200, content=photo or png())
        if request.url.path.endswith("/0c52d88c-fbcb-436e/"):
            return httpx.Response(200, json=OPENVERSE_ITEM)
        if request.url.path == "/v1/images/":
            assert request.url.params["q"] == "Tomato Rice"
            return httpx.Response(200, json={"results": [OPENVERSE_ITEM, {"id": "no-url"}]})
        return httpx.Response(404)
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def test_pictures_become_small_webp():
    webp = to_webp(png())
    with Image.open(io.BytesIO(webp)) as image:
        assert image.format == "WEBP" and max(image.size) == 1024
    with pytest.raises(BadPhoto) as error:
        to_webp(b"not a picture")
    assert error.value.reason == "not_an_image"


def test_search_and_credit():
    assert search_query("Lemon Rice (Chitranna)") == "Lemon Rice Chitranna"
    assert search_queries("Lemon Rice (Chitranna)") == ["Lemon Rice Chitranna", "Lemon Rice", "Chitranna", "Rice food"]
    assert search_queries("Drumstick Sambar") == ["Drumstick Sambar", "Sambar food"]

    async def only_sambar(query):
        return [{"id": "x"}] if query == "Sambar food" else []
    assert asyncio.run(search_photos_for("Drumstick Sambar", only_sambar)) == ("Sambar food", [{"id": "x"}])
    assert credit_of(OPENVERSE_ITEM) == {"text": "Photo: avlxyz, CC BY-SA 2.0",
                                         "url": "https://www.flickr.com/photos/x/1222357676"}
    assert credit_of({"creator": "Someone", "license": "cc0"})["text"] == "Photo: Someone, CC0"
    results = asyncio.run(search_photos("Tomato Rice", client=fake_openverse()))
    assert [r["id"] for r in results] == ["0c52d88c-fbcb-436e"]   # results without a photo address are left out
    data, credit = asyncio.run(fetch_photo("0c52d88c-fbcb-436e", client=fake_openverse()))
    assert data.startswith(b"\x89PNG") and credit["text"] == "Photo: avlxyz, CC BY-SA 2.0"
    with pytest.raises(PhotoSearchError):
        asyncio.run(fetch_photo("../../etc", client=fake_openverse()))     # only real Openverse ids


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("ADMINS", "carol@example.com")
    monkeypatch.setitem(test_app.TOKENS, "carol-token",
                        {"sub": "carol", "email": "carol@example.com", "exp": time.time() + 3600})
    monkeypatch.setattr("app.main.search_photos", lambda query: search_photos(query, client=fake_openverse()))
    monkeypatch.setattr("app.main.fetch_photo", lambda photo_id: fetch_photo(photo_id, client=fake_openverse()))
    with make_client(tmp_path, monkeypatch) as test_client:
        yield test_client


def upload_photo(client, library, rid, headers=ALICE, data=None):
    return client.post(f"/api/recipes/{library}/{rid}/image", headers=headers,
                       files={"file": ("photo.png", data or png(), "image/png")})


def test_pick_a_photo_from_the_search(client):
    rid = add(client, "rice.txt", "Tomato Rice", visibility="shared")["recipes"][0]["id"]
    assert client.get(f"/api/recipes/shared/{rid}", headers=ALICE).json()["image"] is None
    assert [r["title"] for r in client.get("/api/admin/photos-needed", headers=CAROL).json()] == ["Tomato Rice"]

    found = client.get(f"/api/recipes/shared/{rid}/photo-search", headers=CAROL).json()
    assert found["query"] == "Tomato Rice" and found["results"][0]["credit"]["text"] == "Photo: avlxyz, CC BY-SA 2.0"
    picked = client.post(f"/api/recipes/shared/{rid}/image/pick", json={"photo_id": found["results"][0]["id"]},
                         headers=CAROL).json()["image"]
    assert picked["source"] == "openverse" and picked["credit"]["url"].startswith("https://www.flickr.com/")
    assert client.get("/api/admin/photos-needed", headers=CAROL).json() == []

    # The address works without the sign-in header (an <img> can't send it), but only as signed.
    picture = client.get(picked["url"])
    assert picture.status_code == 200 and picture.headers["content-type"] == "image/webp"
    assert client.get(picked["url"].replace("sig=", "sig=x")).status_code == 404
    assert client.get(picked["url"].split("?")[0]).status_code == 404

    # Only admins (or whoever shared it) may search or pick for a shared recipe.
    assert client.get(f"/api/recipes/shared/{rid}/photo-search", headers=BOB).status_code == 403
    assert client.get("/api/admin/photos-needed", headers=BOB).status_code == 403


def test_photo_search_down(client, monkeypatch):
    async def down(query):
        raise PhotoSearchError("timeout")
    monkeypatch.setattr("app.main.search_photos", down)
    rid = add(client, "rice.txt", "Tomato Rice")["recipes"][0]["id"]
    response = client.get(f"/api/recipes/mine/{rid}/photo-search?q=thakkali sadam", headers=ALICE)
    assert response.status_code == 503 and response.json()["detail"] == {"reason": "photo_search_failed"}


def test_upload_own_photo(client):
    rid = add(client, "rice.txt", "Tomato Rice")["recipes"][0]["id"]   # Alice's private recipe
    first = upload_photo(client, "mine", rid).json()["image"]
    assert first["source"] == "photo" and first["credit"] is None and first["url"].startswith("/media/users/alice/")
    second = upload_photo(client, "mine", rid, data=png(colour=(30, 120, 60))).json()["image"]
    assert second["url"] != first["url"] and client.get(first["url"]).status_code == 404   # the old file is gone
    assert client.delete(f"/api/recipes/mine/{rid}/image", headers=ALICE).json()["image"] is None
    bad = upload_photo(client, "mine", rid, data=b"hello")
    assert bad.status_code == 400 and bad.json()["detail"] == {"reason": "not_an_image"}


def test_who_can_change_a_picture(client):
    rid = add(client, "shared.txt", "Lemon Rice", visibility="shared")["recipes"][0]["id"]   # Alice shared it
    assert client.get(f"/api/recipes/shared/{rid}", headers=BOB).json()["can_change_image"] is False
    assert upload_photo(client, "shared", rid, headers=BOB).status_code == 403
    assert upload_photo(client, "shared", rid, headers=ALICE).status_code == 200    # she shared it
    assert client.get(f"/api/recipes/shared/{rid}", headers=CAROL).json()["can_change_image"] is True   # admin
    assert client.delete(f"/api/recipes/shared/{rid}/image", headers=CAROL).status_code == 200
    assert upload_photo(client, "mine", "nothing", headers=BOB).status_code == 404


def test_pictures_of_removed_recipes_are_cleaned_up(tmp_path):
    from tests.test_ask import recipe
    store = ImageStore(tmp_path / "shared", "shared")
    store.save(recipe(), to_webp(png()), "photo")
    store.prune({"something-else"})
    assert store.entry("tomato-rice") is None and list((tmp_path / "shared").glob("*.webp")) == []
