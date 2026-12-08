package movies

import (
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"testing"

	"github.com/gin-gonic/gin"
	movieCache "movieAGI/go_backend/cache/movie"
)

func TestLocalPostersReachCachedDetailsAndHTTP(t *testing.T) {
	directory := t.TempDir()
	t.Setenv("MOVIE_POSTER_DIR", directory)
	router := gin.New()
	router.GET("/posters/:filename", LocalPoster)
	detail := &movieCache.MovieDetail{ID: 42}
	if got := convertCacheToMovieInfo(detail).Poster; got != "/placeholder.svg" {
		t.Fatalf("missing cached detail poster: %s", got)
	}
	// A download added after router initialization must be immediately visible.
	if err := os.WriteFile(filepath.Join(directory, "42.jpg"), []byte("downloaded JPEG"), 0600); err != nil {
		t.Fatal(err)
	}
	if got := convertCacheToMovieInfo(detail).Poster; got != "/posters/42.jpg" {
		t.Fatalf("cached detail did not pick up new local image: %s", got)
	}
	for _, test := range []struct {
		path string
		code int
	}{
		{"/posters/42.jpg", http.StatusOK},
		{"/posters/999.jpg", http.StatusNotFound},
		{"/posters/42.jpg.part", http.StatusNotFound},
		{"/posters/042.jpg", http.StatusNotFound},
		{"/posters/-42.jpg", http.StatusNotFound},
	} {
		response := httptest.NewRecorder()
		router.ServeHTTP(response, httptest.NewRequest(http.MethodGet, test.path, nil))
		if response.Code != test.code {
			t.Fatalf("%s: status %d, want %d", test.path, response.Code, test.code)
		}
		if test.code == http.StatusOK && (response.Body.String() != "downloaded JPEG" || response.Header().Get("Cache-Control") == "") {
			t.Fatalf("image response or caching headers missing: %s", response.Body.String())
		}
	}
}
