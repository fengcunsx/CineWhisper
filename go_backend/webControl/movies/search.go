package movies

import (
	"context"
	"movieAGI/go_backend/models/movies"
	"movieAGI/go_backend/models/movies/src"
	"net/http"
	"strconv"
	"time"

	"github.com/gin-gonic/gin"
)

// 电影搜索功能
func SearchMovies(c *gin.Context) {
	ctx, cancel := context.WithTimeout(c.Request.Context(), 10*time.Second)
	defer cancel()

	query := c.DefaultQuery("q", "")
	if query == "" {
		c.JSON(http.StatusBadRequest, gin.H{"error": "query parameter is required"})
		return
	}

	// 解析分页参数
	page := c.DefaultQuery("page", "0")
	pageInt, _ := strconv.Atoi(page)
	if pageInt < 0 {
		pageInt = 0
	}
	limit := c.DefaultQuery("limit", "10")
	limitInt, _ := strconv.Atoi(limit)
	if limitInt <= 0 {
		limitInt = 10
	}
	offset := pageInt * limitInt

	movieIds, err := src.FuzzySearch(limitInt, offset, query, movies.DefaultDB, ctx)
	if err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": "搜索失败: " + err.Error()})
		return
	}
	infos, err := src.MovieInfoBatch(movieIds, movies.DefaultDB, ctx)
	if err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": "获取电影详情失败: " + err.Error()})
		return
	}

	hasMore := len(infos) == limitInt
	c.JSON(http.StatusOK, gin.H{
		"page":    pageInt,
		"limit":   limitInt,
		"hasMore": hasMore,
		"movies":  infos,
	})
}
