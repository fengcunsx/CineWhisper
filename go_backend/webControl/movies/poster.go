package movies

import (
	"net/http"
	"strconv"
	"strings"

	"github.com/gin-gonic/gin"
	"movieAGI/go_backend/models/movies/src"
)

// LocalPoster serves new downloads immediately, including files added after
// Next.js started. No login or external image host is needed to render a poster.
func LocalPoster(c *gin.Context) {
	name := c.Param("filename")
	id, err := strconv.Atoi(strings.TrimSuffix(name, ".jpg"))
	if err != nil || id <= 0 || name != strconv.Itoa(id)+".jpg" {
		c.Status(http.StatusNotFound)
		return
	}
	path := src.MoviePosterPath(id)
	if path == "" {
		c.Status(http.StatusNotFound)
		return
	}
	c.Header("Cache-Control", "public, max-age=86400")
	c.File(path)
}
