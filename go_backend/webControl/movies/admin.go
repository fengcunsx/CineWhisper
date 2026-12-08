package movies

import (
	"errors"
	"github.com/gin-gonic/gin"
	"movieAGI/go_backend/models/movies"
	"movieAGI/go_backend/models/movies/src"
	"net/http"
)

// 管理员操作

// 添加电影
// 仅仅添加电影名称和日期
// 后续可修改类别
type addMovieRequest struct {
	Titles []string `json:"titles"`
	Years  []int    `json:"years"`
}

func parseMovie(request addMovieRequest) ([]src.Movie, error) {
	if len(request.Titles) != len(request.Years) {
		return nil, errors.New("titles and years don't match")
	}
	movies := make([]src.Movie, len(request.Titles))
	for i, title := range request.Titles {
		movies[i].Title = title
		movies[i].Year = request.Years[i]
	}
	return movies, nil
}

func AddMovies(c *gin.Context) {
	movieRequest := addMovieRequest{}
	err := c.ShouldBindJSON(&movieRequest)
	if err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": err.Error()})
		return
	}

	// 解析电影
	moviesList, err := parseMovie(movieRequest)
	if err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": err.Error()})
		return
	}

	tx := movies.DefaultDB.Begin()
	err = src.AddMovie(tx, moviesList...)
	if err != nil {
		tx.Rollback()
		c.JSON(http.StatusBadRequest, gin.H{"error": err.Error()})
		return
	}
	tx.Commit()
	c.String(http.StatusOK, "添加成功")
}
