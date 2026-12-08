package movies

import (
	"context"
	"log"

	"github.com/gin-gonic/gin"
	"movieAGI/go_backend/cache"
	"movieAGI/go_backend/models/movies"
	"movieAGI/go_backend/models/movies/src"
	"net/http"
	"strconv"
	"time"
)

// 获取用户对电影的评分
func GetUserRating(c *gin.Context) {
	userID, exist := c.Get("user")
	if !exist {
		c.JSON(http.StatusBadRequest, gin.H{"error": "user not found"})
		return
	}

	movieIDStr := c.Query("movieId")
	if movieIDStr == "" {
		c.JSON(http.StatusBadRequest, gin.H{"error": "movieId is required"})
		return
	}
	movieID, err := strconv.ParseUint(movieIDStr, 10, 64)
	if err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": "invalid movie id"})
		return
	}

	var rating src.Rating
	result := movies.DefaultDB.Where("user_id = ? AND movie_id = ?", userID.(uint), uint(movieID)).First(&rating)
	if result.Error != nil {
		// 没有找到评分，返回 null
		c.JSON(http.StatusOK, gin.H{"rating": nil})
		return
	}

	c.JSON(http.StatusOK, gin.H{"rating": rating.RatingScore})
}

// 提交评分
func CommitRating(c *gin.Context) {
	userID, exist := c.Get("user")
	if !exist {
		c.JSON(http.StatusBadRequest, gin.H{"error": "user not found"})
		return
	}

	movieIDStr := c.PostForm("movieId")
	movieID, err := strconv.ParseUint(movieIDStr, 10, 64)
	if err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": "invalid movie id"})
		return
	}

	score64, err := strconv.ParseFloat(c.PostForm("score"), 32)
	if err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": "invalid score"})
		return
	}
	score := float32(score64)
	if score < 0 || score > 5 {
		c.JSON(http.StatusBadRequest, gin.H{"error": "score must be between 0 and 5"})
		return
	}

	// 检查用户是否已经评分
	var existingRating src.Rating
	err = movies.DefaultDB.Where("user_id = ? AND movie_id = ?", userID.(uint), uint(movieID)).First(&existingRating).Error

	isUpdate := err == nil && existingRating.RatingScore > 0

	rate := src.Rating{
		UserId:      userID.(uint),
		MovieId:     uint(movieID),
		RatingScore: score,
		Time:        time.Now(),
	}

	err = src.CommitRating([]*src.Rating{&rate}, movies.DefaultDB)
	if err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": err.Error()})
		return
	}

	// 写入 Redis pending 缓存（异步聚合）
	if cache.Global != nil {
		go func(movieID int, score float64, isUpdate bool, oldScore float32) {
			ctx := context.Background()
			if isUpdate {
				// 更新评分：记录差值，count=0
				delta := float64(score) - float64(oldScore)
				if err := cache.Global.Pending().UpdatePending(ctx, movieID, delta); err != nil {
					log.Printf("[Rating] Failed to update pending: %v", err)
				} else {
					log.Printf("[Rating] Updated pending: movieID=%d, oldScore=%.1f, newScore=%.1f, delta=%.1f", movieID, oldScore, score, delta)
				}
			} else {
				// 新评分：增加 sum 和 count
				if err := cache.Global.Pending().Incr(ctx, movieID, score, 1); err != nil {
					log.Printf("[Rating] Failed to write pending: %v", err)
				} else {
					log.Printf("[Rating] Wrote pending: movieID=%d, score=%.1f", movieID, score)
				}
			}
		}(int(movieID), float64(score), isUpdate, existingRating.RatingScore)
	}

	c.JSON(http.StatusOK, gin.H{"message": "success"})
}
