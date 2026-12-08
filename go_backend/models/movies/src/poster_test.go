package src

import (
	"os"
	"path/filepath"
	"testing"
)

func TestMoviePosterUsesOnlyCompletedFiles(t *testing.T) {
	directory := t.TempDir()
	t.Setenv("MOVIE_POSTER_DIR", directory)
	for _, id := range []int{-1, 0, 42} {
		if got := MoviePoster(id); got != "/placeholder.svg" {
			t.Fatalf("missing %d: got %s", id, got)
		}
	}
	if err := os.WriteFile(filepath.Join(directory, "42.jpg.part"), []byte("partial"), 0600); err != nil {
		t.Fatal(err)
	}
	if got := MoviePoster(42); got != "/placeholder.svg" {
		t.Fatalf("partial download exposed: %s", got)
	}
	if err := os.WriteFile(filepath.Join(directory, "42.jpg"), nil, 0600); err != nil {
		t.Fatal(err)
	}
	if got := MoviePoster(42); got != "/placeholder.svg" {
		t.Fatalf("empty download exposed: %s", got)
	}
	if err := os.WriteFile(filepath.Join(directory, "42.jpg"), []byte("verified download"), 0600); err != nil {
		t.Fatal(err)
	}
	if got := MoviePoster(42); got != "/posters/42.jpg" {
		t.Fatalf("new download not visible: %s", got)
	}
	if err := os.Remove(filepath.Join(directory, "42.jpg")); err != nil {
		t.Fatal(err)
	}
	if got := MoviePoster(42); got != "/placeholder.svg" {
		t.Fatalf("removed download not handled: %s", got)
	}
}
