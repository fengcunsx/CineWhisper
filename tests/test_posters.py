"""Offline checks for matching movie identities and publishing valid downloads."""
import csv
from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

from tools.download_posters import PosterPage, candidates, download, page_poster


class Response:
    def __init__(self, status, content):
        self.status_code = status
        self.content = content
        self.headers = {"Content-Type": "image/png"}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def raise_for_status(self):
        if self.status_code >= 400:
            raise AssertionError("unexpected request")

    def iter_content(self, size):
        yield self.content


class PosterTests(unittest.TestCase):
    def test_page_parser_accepts_only_official_poster_images(self):
        parser = PosterPage()
        parser.feed('<img class="profile" src="https://media.themoviedb.org/t/p/w500/actor.jpg">'
                    '<img class="poster" src="https://other.example/w500/wrong.jpg">'
                    '<img class="poster w-full" src="https://media.themoviedb.org/t/p/w300_and_h450_face/right.jpg">')
        self.assertEqual(parser.path, "/right.jpg")

    def test_page_refresh_requires_matching_imdb_identity(self):
        response = Response(200, b"")
        response.text = '<a href="https://www.imdb.com/title/tt9999999/">IMDb</a><img class="poster" src="https://media.themoviedb.org/t/p/w500/wrong.jpg">'
        with patch("tools.download_posters.session") as session:
            session.return_value.get.return_value = response
            path, status = page_poster({"tmdb_id": "862", "imdb_id": "tt0114709"})
        self.assertEqual(path, "")
        self.assertEqual(status, "page_identity_unconfirmed")

    def test_matching_rejects_conflicting_identity_and_uses_imdb_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            links = root / "links.csv"
            links.write_text("movieId,imdbId,tmdbId\n1,114709,862\n2,113497,\n3,123456,\n", encoding="utf-8")
            metadata = root / "metadata.csv"
            with metadata.open("w", newline="", encoding="utf-8") as output:
                writer = csv.writer(output)
                writer.writerow(["id", "imdb_id", "poster_path"])
                writer.writerows([
                    [862, "tt9999999", "/wrong.jpg"],
                    [862, "tt0114709", "/right.jpg"],
                    [8844, "tt0113497", "/fallback.jpg"],
                    [862, "tt0114709", "/../../unsafe.jpg"],
                    [789, "tt0123456", ""],
                ])
            result = candidates(links, [metadata])
            self.assertEqual(result[0]["paths"], ["/right.jpg"])
            self.assertEqual(result[1]["paths"], ["/fallback.jpg"])
            self.assertEqual(result[2]["paths"], [])
            self.assertEqual(result[2]["resolved_tmdb_id"], "789")

    def test_download_tries_next_path_and_converts_png_to_jpeg(self):
        stream = BytesIO()
        Image.new("RGBA", (20, 30), "red").save(stream, format="PNG")
        item = {"movie_id": 1, "tmdb_id": "862", "imdb_id": "tt0114709",
                "paths": ["/old.jpg", "/new.png"]}
        with tempfile.TemporaryDirectory() as directory, patch("tools.download_posters.session") as session:
            session.return_value.get.side_effect = [Response(404, b""), Response(200, stream.getvalue())]
            result = download(item, Path(directory), "w500")
            self.assertEqual(result["status"], "downloaded")
            with Image.open(Path(directory) / "1.jpg") as image:
                self.assertEqual(image.format, "JPEG")
                self.assertEqual(image.size, (20, 30))
            self.assertFalse(list(Path(directory).glob("*.part")))

    def test_corrupt_image_is_never_published(self):
        item = {"movie_id": 1, "tmdb_id": "862", "imdb_id": "tt0114709", "paths": ["/bad.jpg"]}
        with tempfile.TemporaryDirectory() as directory, patch("tools.download_posters.session") as session, patch("tools.download_posters.time.sleep"):
            session.return_value.get.side_effect = lambda *a, **kw: Response(200, b"not an image")
            result = download(item, Path(directory), "w500")
            self.assertEqual(result["status"], "unavailable")
            self.assertEqual(list(Path(directory).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
