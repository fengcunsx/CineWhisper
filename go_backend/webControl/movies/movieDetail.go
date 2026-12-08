package movies

import (
	"encoding/json"
	"strings"

	"github.com/gin-gonic/gin"
	"movieAGI/go_backend/cache"
	movieCache "movieAGI/go_backend/cache/movie"
	"movieAGI/go_backend/models/movies"
	"movieAGI/go_backend/models/movies/src"
	"net/http"
	"strconv"
)

// 返回一个电影详情页面的信息
func MovieDetail(c *gin.Context) {
	movieIDStr := c.Param("id")
	parseUint, err := strconv.ParseUint(movieIDStr, 10, 64)
	if err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": err.Error()})
		return
	}
	movieID := int(parseUint)
	ctx := c.Request.Context()

	// 1. 布隆过滤器检查（如果缓存可用）
	if cache.Global != nil {
		if !cache.Global.Movie().MayExist(movieID) {
			c.JSON(http.StatusNotFound, gin.H{"error": "movie not found"})
			return
		}
	}

	// 2. 尝试从缓存获取
	if cache.Global != nil {
		detail, err := cache.Global.Movie().GetDetail(ctx, movieID)
		if err == nil && detail != nil {
			// 缓存命中，转换为 MovieInfoStruct 返回
			info := convertCacheToMovieInfo(detail)
			c.JSON(http.StatusOK, info)
			return
		}
	}

	// 3. 缓存未命中，查 PG
	info, err := src.MovieInfo(uint(movieID), movies.DefaultDB, ctx)
	if err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": "获取电影详情失败" + err.Error()})
		return
	}
	c.JSON(http.StatusOK, info)
}

// convertCacheToMovieInfo 将缓存的 MovieDetail 转换为 MovieInfoStruct
func convertCacheToMovieInfo(detail *movieCache.MovieDetail) src.MovieInfoStruct {
	// 解析 Directors
	var directors []string
	if detail.Directors != "" {
		json.Unmarshal([]byte(detail.Directors), &directors)
	}
	directorStr := strings.Join(directors, " & ")

	// 解析 Actors
	var actors []string
	if detail.Actors != "" {
		json.Unmarshal([]byte(detail.Actors), &actors)
	}

	// 解析 Genres
	var genres []string
	if detail.Genres != "" {
		json.Unmarshal([]byte(detail.Genres), &genres)
	}

	// 解析 ReleaseDate 和 Year
	releaseDate := detail.ReleaseDate
	year := ""
	if releaseDate != "" {
		if len(releaseDate) >= 4 {
			year = releaseDate[:4]
		}
	}

	info := src.MovieInfoStruct{
		ID:          detail.ID,
		Title:       detail.Title,
		Poster:      src.MoviePoster(detail.ID),
		Rating:      detail.AvgRating,
		Year:        year,
		Director:    &directorStr,
		Actors:      actors,
		Genres:      genres,
		ReleaseDate: &releaseDate,
		Reviews:     &detail.RatingCount,
		Description: &detail.Overview,
	}
	return info
}
