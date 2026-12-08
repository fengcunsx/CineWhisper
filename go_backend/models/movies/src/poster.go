package src

import (
	"os"
	"path/filepath"
	"strconv"
)

// MoviePoster uses only completed local downloads. Missing posters stay usable
// while the resumable downloader is running, without caching absence in Redis.
func MoviePoster(movieID int) string {
	if MoviePosterPath(movieID) == "" {
		return "/placeholder.svg"
	}
	return "/posters/" + strconv.Itoa(movieID) + ".jpg"
}

// MoviePosterPath resolves a numeric movie ID, never an arbitrary URL path.
func MoviePosterPath(movieID int) string {
	if movieID <= 0 {
		return ""
	}
	directory := os.Getenv("MOVIE_POSTER_DIR")
	if directory == "" {
		directory = filepath.Join("..", "frontend", "public", "posters")
	}
	name := strconv.Itoa(movieID) + ".jpg"
	info, err := os.Stat(filepath.Join(directory, name))
	if err != nil || !info.Mode().IsRegular() || info.Size() == 0 {
		return ""
	}
	return filepath.Join(directory, name)
}
