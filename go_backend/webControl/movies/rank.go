package movies

import (
	"fmt"
	"github.com/gin-gonic/gin"
	"movieAGI/go_backend/cache"
	"movieAGI/go_backend/models/movies"
	"movieAGI/go_backend/models/movies/src"
	"net/http"
	"strconv"
)

func GetTopK(c *gin.Context) {
	limit := c.DefaultQuery("limit", "10")
	limitInt, _ := strconv.Atoi(limit)
	if limitInt <= 0 {
		limitInt = 10
	}

	page := c.DefaultQuery("page", "0")
	pageInt, _ := strconv.Atoi(page)
	if pageInt < 0 {
		pageInt = 0
	}
	offset := pageInt * limitInt

	ctx := c.Request.Context()

	// 1. 缓存不支持分页（缓存的是完整的 TopK），分页请求直接查 PG
	var ids []int
	var err error

	if pageInt == 0 && cache.Global != nil {
		// 第一页可以尝试从缓存获取
		ids, err = cache.Global.Movie().GetTopK(ctx, limitInt)
	}

	// 2. 缓存未命中或缓存不可用或非第一页，查 PG
	if err != nil || len(ids) == 0 || cache.Global == nil || pageInt > 0 {
		ids, err = src.TopK(limitInt, offset, movies.DefaultDB, ctx)
		if err != nil {
			c.JSON(http.StatusBadRequest, gin.H{"error": fmt.Errorf("get topk movie error: %v", err.Error())})
			return
		}
	}

	// 3. 获取电影详情
	movieInfos, err := src.MovieInfoBatch(ids, movies.DefaultDB, ctx)
	if err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": fmt.Errorf("get movie info error: %v", err.Error())})
		return
	}

	hasMore := len(ids) == limitInt
	c.JSON(http.StatusOK, gin.H{
		"movies":  movieInfos,
		"page":    pageInt,
		"hasMore": hasMore,
	})
}

func GetHotK(c *gin.Context) {
	limit := c.DefaultQuery("limit", "10")
	limitInt, _ := strconv.Atoi(limit)
	if limitInt <= 0 {
		limitInt = 10
	}

	page := c.DefaultQuery("page", "0")
	pageInt, _ := strconv.Atoi(page)
	if pageInt < 0 {
		pageInt = 0
	}
	offset := pageInt * limitInt

	ctx := c.Request.Context()

	// 1. 缓存不支持分页，分页请求直接查 PG
	var ids []int
	var err error

	if pageInt == 0 && cache.Global != nil {
		// 第一页可以尝试从缓存获取
		ids, err = cache.Global.Movie().GetHotK(ctx, limitInt)
	}

	// 2. 缓存未命中或缓存不可用或非第一页，查 PG
	if err != nil || len(ids) == 0 || cache.Global == nil || pageInt > 0 {
		ids, err = src.HotK(limitInt, offset, movies.DefaultDB, ctx)
		if err != nil {
			c.JSON(http.StatusBadRequest, gin.H{"error": fmt.Errorf("get hotk movie error: %v", err.Error())})
			return
		}
	}

	// 3. 获取电影详情
	movieInfos, err := src.MovieInfoBatch(ids, movies.DefaultDB, ctx)
	if err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": fmt.Errorf("get movie info error: %v", err.Error())})
		return
	}

	hasMore := len(ids) == limitInt
	c.JSON(http.StatusOK, gin.H{
		"movies":  movieInfos,
		"page":    pageInt,
		"hasMore": hasMore,
	})
}
